"""Daily scheduled job: export yesterday's advisories to S3 as CSV."""

from __future__ import annotations

import csv
import io
import os
from datetime import datetime, timedelta, timezone

from boto3.dynamodb.conditions import Attr

from .common import logger, readings_table, s3

COLUMNS = ["fieldId", "recordedAt", "irrigate", "water_mm", "et0_mm", "fungal_level", "fungal_score", "alerted"]


def rows_for(items):
    for it in items:
        adv = it["advisory"]
        yield {
            "fieldId": it["fieldId"],
            "recordedAt": it["recordedAt"],
            "irrigate": adv["irrigation"]["irrigate"],
            "water_mm": adv["irrigation"]["water_mm"],
            "et0_mm": adv["irrigation"]["et0_mm"],
            "fungal_level": adv["fungal"]["level"],
            "fungal_score": adv["fungal"]["score"],
            "alerted": it.get("alerted", False),
        }


def handler(event, context):
    day = (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()
    table = readings_table()

    items, kwargs = [], {"FilterExpression": Attr("recordedAt").begins_with(day)}
    while True:
        page = table.scan(**kwargs)
        items.extend(page.get("Items", []))
        if "LastEvaluatedKey" not in page:
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=COLUMNS)
    writer.writeheader()
    writer.writerows(rows_for(items))

    key = f"reports/{day}.csv"
    s3().put_object(Bucket=os.environ["REPORTS_BUCKET"], Key=key,
                    Body=buf.getvalue().encode(), ContentType="text/csv")
    logger.info("wrote %d rows to s3://%s/%s", len(items), os.environ["REPORTS_BUCKET"], key)
    return {"rows": len(items), "key": key}
