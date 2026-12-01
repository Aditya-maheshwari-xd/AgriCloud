"""POST /fields/{fieldId}/readings and GET /fields/{fieldId}/advisory.

A sensor (or the farmer's app) posts a daily summary plus the last 24-48 hourly
temperature/humidity readings, and optionally the rain forecast for the next 24 h. We store the reading, compute irrigation and
fungal-risk advice, save it, and send an SMS/email through SNS when action is needed.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone

from boto3.dynamodb.conditions import Key

from agricloud import fungal, irrigation

from .common import (
    BadRequest,
    NotFound,
    api,
    fields_table,
    logger,
    parse_body,
    readings_table,
    require,
    response,
    sns,
    to_dynamo,
)


def _load_field(field_id: str) -> dict:
    item = fields_table().get_item(Key={"fieldId": field_id}).get("Item")
    if not item:
        raise NotFound(f"field {field_id} not found")
    return item


def build_advisory(field: dict, body: dict, now: datetime) -> dict:
    hourly = body.get("hourly", [])
    if not isinstance(hourly, list) or not hourly:
        raise BadRequest("'hourly' must be a non-empty list of {temp_c, humidity_pct}")
    readings = [fungal.HourlyReading(float(h["temp_c"]), float(h["humidity_pct"])) for h in hourly]

    irr = irrigation.advise(
        crop=field["crop"],
        stage=field["stage"],
        soil=field["soil"],
        root_depth_m=float(field["root_depth_m"]),
        t_min=float(body["t_min"]),
        t_max=float(body["t_max"]),
        rainfall_mm=float(body.get("rainfall_mm", 0)),
        soil_moisture_pct=float(body["soil_moisture_pct"]),
        latitude=float(field["latitude"]),
        day_of_year=now.timetuple().tm_yday,
        forecast_rain_mm=float(body.get("forecast_rain_mm", 0)),
    )
    risk = fungal.assess(readings, crop=field["crop"])
    return {"irrigation": irr.to_dict(), "fungal": risk.to_dict()}


def _notify(field: dict, advisory: dict) -> bool:
    topic = os.environ.get("ALERTS_TOPIC_ARN")
    irr, risk = advisory["irrigation"], advisory["fungal"]
    if not topic or not (irr["irrigate"] or risk["level"] == "HIGH"):
        return False

    lines = [f"AgriCloud alert for {field['name']} ({field['crop']})"]
    if irr["irrigate"]:
        lines.append(irr["message"])
    if risk["level"] == "HIGH":
        lines.append(f"Fungal risk HIGH: {risk['advice']}")
    sns().publish(
        TopicArn=topic,
        Subject="AgriCloud field alert",
        Message="\n".join(lines),
        MessageAttributes={"fieldId": {"DataType": "String", "StringValue": field["fieldId"]}},
    )
    return True


@api
def submit(event, context):
    field_id = event["pathParameters"]["fieldId"]
    field = _load_field(field_id)
    body = parse_body(event)
    require(body, "t_min", "t_max", "soil_moisture_pct", "hourly")

    now = datetime.now(timezone.utc)
    advisory = build_advisory(field, body, now)
    alerted = _notify(field, advisory)

    item = {
        "fieldId": field_id,
        "recordedAt": now.isoformat(),
        "input": {k: body[k] for k in ("t_min", "t_max", "soil_moisture_pct") if k in body}
        | {"rainfall_mm": body.get("rainfall_mm", 0),
           "forecast_rain_mm": body.get("forecast_rain_mm", 0)},
        "advisory": advisory,
        "alerted": alerted,
    }
    readings_table().put_item(Item=to_dynamo(item))
    logger.info("advisory stored field=%s irrigate=%s fungal=%s", field_id,
                advisory["irrigation"]["irrigate"], advisory["fungal"]["level"])
    return response(201, item)


@api
def latest(event, context):
    field_id = event["pathParameters"]["fieldId"]
    _load_field(field_id)
    result = readings_table().query(
        KeyConditionExpression=Key("fieldId").eq(field_id),
        ScanIndexForward=False,
        Limit=1,
    )
    items = result.get("Items", [])
    if not items:
        raise NotFound("no readings yet for this field")
    return response(200, items[0])
