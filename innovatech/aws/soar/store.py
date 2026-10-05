import json
import os
import time
import boto3
from metrics import emit_metric

dynamodb = boto3.resource("dynamodb")
TABLE_NAME = os.environ.get("EVENTS_TABLE_NAME")
table = dynamodb.Table(TABLE_NAME)

TTL_DAYS = int(os.environ.get("TTL_DAYS", "30"))


def handler(event, context):
    try:
        detail = event.get("detail", {})
        event_id = str(detail.get("id", event.get("id", f"evt-{int(time.time() * 1000)}")))
        event_type = detail.get("type", "unknown")
        severity = detail.get("severity", "unknown")

        now = int(time.time())
        ttl_expire = now + (TTL_DAYS * 86400)

        item = {
            "event_id": event_id,
            "timestamp": now,
            "ttl": ttl_expire,
            "type": event_type,
            "severity": severity,
            "detail": json.dumps(detail),
            "raw_event": json.dumps(event),
        }
        if "source_ip" in detail:
            item["source_ip"] = str(detail["source_ip"])

        table.put_item(Item=item)

        emit_metric(
            "ActionSucceeded",
            1.0,
            dimensions={"Service": "SOAR", "Action": "Store"},
        )
        return {"status": "success", "event_id": event_id}
    except Exception as e:
        print(f"Error storing event in DynamoDB: {e}")
        emit_metric(
            "ActionFailed",
            1.0,
            dimensions={"Service": "SOAR", "Action": "Store"},
            properties={"Error": str(e)},
        )
        raise e
