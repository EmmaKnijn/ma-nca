import json
import os
import boto3
from metrics import emit_metric

sns = boto3.client("sns")
TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN")


def handler(event, context):
    try:
        detail = event.get("detail", {})
        event_id = detail.get("id", event.get("id", "unknown"))
        event_type = detail.get("type", "unknown")
        severity = str(detail.get("severity", "unknown")).upper()
        source_ip = detail.get("source_ip", "n/a")

        subject = f"[SOAR Alert] {severity}: {event_type}"
        message = (
            f"Innovatech SOAR Security Alert\n"
            f"================================\n"
            f"Event ID:    {event_id}\n"
            f"Type:        {event_type}\n"
            f"Severity:    {severity}\n"
            f"Source IP:   {source_ip}\n"
            f"\nFull Event Payload:\n"
            f"{json.dumps(detail, indent=2)}\n"
        )

        sns.publish(
            TopicArn=TOPIC_ARN,
            Subject=subject[:100],
            Message=message,
        )

        emit_metric(
            "ActionSucceeded",
            1.0,
            dimensions={"Service": "SOAR", "Action": "Notify"},
        )
        return {"status": "success", "event_id": event_id}
    except Exception as e:
        print(f"Error executing notify action: {e}")
        emit_metric(
            "ActionFailed",
            1.0,
            dimensions={"Service": "SOAR", "Action": "Notify"},
            properties={"Error": str(e)},
        )
        raise e
