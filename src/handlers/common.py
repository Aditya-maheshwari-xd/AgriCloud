"""Helpers shared by all Lambda handlers."""

from __future__ import annotations

import json
import logging
import os
from decimal import Decimal
from functools import lru_cache

import boto3

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))


class BadRequest(Exception):
    pass


class NotFound(Exception):
    pass


@lru_cache(maxsize=None)
def _dynamodb():
    return boto3.resource("dynamodb")


def fields_table():
    return _dynamodb().Table(os.environ["FIELDS_TABLE"])


def readings_table():
    return _dynamodb().Table(os.environ["READINGS_TABLE"])


@lru_cache(maxsize=None)
def sns():
    return boto3.client("sns")


@lru_cache(maxsize=None)
def s3():
    return boto3.client("s3")


def _default(o):
    if isinstance(o, Decimal):
        return int(o) if o == o.to_integral_value() else float(o)
    raise TypeError(f"not serializable: {type(o)}")


def to_dynamo(obj):
    """DynamoDB does not accept floats, so round-trip through Decimal."""
    return json.loads(json.dumps(obj), parse_float=Decimal)


def response(status: int, body) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Access-Control-Allow-Origin": "*"},
        "body": json.dumps(body, default=_default),
    }


def parse_body(event) -> dict:
    try:
        body = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError as exc:
        raise BadRequest("request body must be valid JSON") from exc
    if not isinstance(body, dict):
        raise BadRequest("request body must be a JSON object")
    return body


def require(body: dict, *keys: str) -> None:
    missing = [k for k in keys if k not in body]
    if missing:
        raise BadRequest(f"missing fields: {', '.join(missing)}")


def api(fn):
    """Turn exceptions into proper HTTP responses and log everything else."""

    def wrapper(event, context):
        try:
            return fn(event, context)
        except BadRequest as exc:
            return response(400, {"error": str(exc)})
        except ValueError as exc:
            return response(400, {"error": str(exc)})
        except NotFound as exc:
            return response(404, {"error": str(exc)})
        except Exception:  # noqa: BLE001
            logger.exception("unhandled error")
            return response(500, {"error": "internal error"})

    return wrapper
