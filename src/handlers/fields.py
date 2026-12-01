"""POST /fields and GET /fields/{fieldId}."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from agricloud.irrigation import CROP_KC, SOIL_AVAILABLE_WATER

from .common import BadRequest, NotFound, api, fields_table, parse_body, require, response, to_dynamo


@api
def create(event, context):
    body = parse_body(event)
    require(body, "name", "crop", "stage", "soil", "root_depth_m", "latitude")

    if body["crop"].lower() not in CROP_KC:
        raise BadRequest(f"crop must be one of {sorted(CROP_KC)}")
    if body["soil"].lower() not in SOIL_AVAILABLE_WATER:
        raise BadRequest(f"soil must be one of {sorted(SOIL_AVAILABLE_WATER)}")

    field = {
        "fieldId": str(uuid.uuid4()),
        "name": str(body["name"])[:100],
        "crop": body["crop"].lower(),
        "stage": body["stage"].lower(),
        "soil": body["soil"].lower(),
        "root_depth_m": float(body["root_depth_m"]),
        "latitude": float(body["latitude"]),
        "phone": body.get("phone"),
        "createdAt": datetime.now(timezone.utc).isoformat(),
    }
    fields_table().put_item(Item=to_dynamo(field))
    return response(201, field)


@api
def get(event, context):
    field_id = event["pathParameters"]["fieldId"]
    item = fields_table().get_item(Key={"fieldId": field_id}).get("Item")
    if not item:
        raise NotFound(f"field {field_id} not found")
    return response(200, item)
