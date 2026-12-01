"""End-to-end handler tests against mocked AWS (moto)."""

import json
import os

import boto3
import pytest
from moto import mock_aws

os.environ.setdefault("AWS_DEFAULT_REGION", "ap-south-1")


@pytest.fixture
def aws():
    with mock_aws():
        ddb = boto3.client("dynamodb")
        ddb.create_table(
            TableName="fields",
            KeySchema=[{"AttributeName": "fieldId", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "fieldId", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        ddb.create_table(
            TableName="readings",
            KeySchema=[
                {"AttributeName": "fieldId", "KeyType": "HASH"},
                {"AttributeName": "recordedAt", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "fieldId", "AttributeType": "S"},
                {"AttributeName": "recordedAt", "AttributeType": "S"},
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        topic = boto3.client("sns").create_topic(Name="alerts")["TopicArn"]
        boto3.client("s3").create_bucket(
            Bucket="reports", CreateBucketConfiguration={"LocationConstraint": "ap-south-1"}
        )
        os.environ.update(FIELDS_TABLE="fields", READINGS_TABLE="readings",
                          ALERTS_TOPIC_ARN=topic, REPORTS_BUCKET="reports")

        from handlers import common
        common._dynamodb.cache_clear()
        common.sns.cache_clear()
        common.s3.cache_clear()
        yield


def _create_field():
    from handlers import fields
    body = {"name": "North plot", "crop": "tomato", "stage": "mid", "soil": "sandy",
            "root_depth_m": 0.6, "latitude": 13.0}
    res = fields.create({"body": json.dumps(body)}, None)
    assert res["statusCode"] == 201
    return json.loads(res["body"])["fieldId"]


def test_create_field_validates_crop(aws):
    from handlers import fields
    body = {"name": "x", "crop": "banana", "stage": "mid", "soil": "loam",
            "root_depth_m": 1, "latitude": 13}
    res = fields.create({"body": json.dumps(body)}, None)
    assert res["statusCode"] == 400


def test_submit_reading_and_fetch_latest(aws):
    from handlers import readings
    field_id = _create_field()
    reading = {"t_min": 26, "t_max": 36, "soil_moisture_pct": 35, "rainfall_mm": 0,
               "hourly": [{"temp_c": 22, "humidity_pct": 95}] * 10
                         + [{"temp_c": 33, "humidity_pct": 55}] * 14}
    res = readings.submit({"pathParameters": {"fieldId": field_id}, "body": json.dumps(reading)}, None)
    assert res["statusCode"] == 201
    item = json.loads(res["body"])
    assert item["advisory"]["irrigation"]["irrigate"] is True
    assert item["advisory"]["fungal"]["level"] == "HIGH"
    assert item["alerted"] is True

    latest = readings.latest({"pathParameters": {"fieldId": field_id}}, None)
    assert latest["statusCode"] == 200
    assert json.loads(latest["body"])["recordedAt"] == item["recordedAt"]


def test_forecast_rain_skips_irrigation_alert(aws):
    from handlers import readings
    field_id = _create_field()
    reading = {"t_min": 26, "t_max": 36, "soil_moisture_pct": 35, "rainfall_mm": 0,
               "forecast_rain_mm": 30,
               "hourly": [{"temp_c": 33, "humidity_pct": 55}] * 24}
    res = readings.submit({"pathParameters": {"fieldId": field_id}, "body": json.dumps(reading)}, None)
    assert res["statusCode"] == 201
    item = json.loads(res["body"])
    assert item["advisory"]["irrigation"]["irrigate"] is False
    assert item["advisory"]["irrigation"]["forecast_rain_mm"] == 30
    assert item["input"]["forecast_rain_mm"] == 30
    assert item["alerted"] is False


def test_unknown_field_returns_404(aws):
    from handlers import readings
    res = readings.latest({"pathParameters": {"fieldId": "nope"}}, None)
    assert res["statusCode"] == 404


def test_bad_json_returns_400(aws):
    from handlers import fields
    res = fields.create({"body": "{not json"}, None)
    assert res["statusCode"] == 400
