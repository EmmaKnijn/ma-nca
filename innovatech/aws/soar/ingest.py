import json
import os
import uuid
import boto3
from metrics import emit_metric

ssm = boto3.client("ssm")
eventbridge = boto3.client("events")

EVENT_BUS_NAME = os.environ.get("EVENT_BUS_NAME", "innovatech-soar-bus")
KEY_PARAM_NAME = os.environ.get("SOAR_KEY_PARAM_NAME", "/soar/ingest_api_key")

_cached_key = None


def get_secret_key():
    global _cached_key
    if _cached_key is None:
        resp = ssm.get_parameter(Name=KEY_PARAM_NAME, WithDecryption=True)
        _cached_key = resp["Parameter"]["Value"]
    return _cached_key


VALID_SEVERITIES = {"low", "medium", "high", "critical"}


def handler(event, context):
    headers = event.get("headers") or {}

    auth_header = None
    for k, v in headers.items():
        if k.lower() == "x-soar-key":
            auth_header = v
            break

    try:
        secret_key = get_secret_key()
    except Exception as e:
        print(f"Error retrieving secret key from SSM: {e}")
        emit_metric("EventsRejected", 1.0, properties={"Reason": "SSMError"})
        return {
            "statusCode": 500,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"error": "Internal server error"}),
        }

    if not auth_header or auth_header != secret_key:
        emit_metric(
            "EventsRejected", 1.0, properties={"Reason": "Unauthorized"}
        )
        return {
            "statusCode": 401,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"error": "Unauthorized"}),
        }

    raw_body = event.get("body")
    if not raw_body:
        emit_metric("EventsRejected", 1.0, properties={"Reason": "EmptyBody"})
        return {
            "statusCode": 400,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"error": "Bad Request: body cannot be empty"}),
        }

    try:
        body = json.loads(raw_body) if isinstance(raw_body, str) else raw_body
    except Exception as e:
        emit_metric("EventsRejected", 1.0, properties={"Reason": "InvalidJSON"})
        return {
            "statusCode": 400,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"error": "Bad Request: invalid JSON"}),
        }

    if not isinstance(body, dict):
        emit_metric(
            "EventsRejected", 1.0, properties={"Reason": "InvalidBodyType"}
        )
        return {
            "statusCode": 400,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"error": "Bad Request: body must be a JSON object"}),
        }

    event_type = body.get("type") or body.get("event_type")
    severity = str(body.get("severity", "")).lower()

    if not event_type or not severity:
        emit_metric(
            "EventsRejected",
            1.0,
            properties={"Reason": "MissingRequiredFields"},
        )
        return {
            "statusCode": 400,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(
                {"error": "Bad Request: 'type' and 'severity' are required"}
            ),
        }

    if severity not in VALID_SEVERITIES:
        emit_metric(
            "EventsRejected", 1.0, properties={"Reason": "InvalidSeverity"}
        )
        return {
            "statusCode": 400,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(
                {
                    "error": f"Bad Request: invalid severity '{severity}'. Must be one of: {sorted(list(VALID_SEVERITIES))}"
                }
            ),
        }

    event_id = str(body.get("id") or uuid.uuid4())
    body["id"] = event_id
    body["type"] = event_type
    body["severity"] = severity

    try:
        eb_entry = {
            "EventBusName": EVENT_BUS_NAME,
            "Source": "soar.ingest",
            "DetailType": "SecurityAlert",
            "Detail": json.dumps(body),
        }
        resp = eventbridge.put_events(Entries=[eb_entry])
        if resp.get("FailedEntryCount", 0) > 0:
            print(f"EventBridge put_events returned failure: {resp}")
            emit_metric(
                "EventsRejected",
                1.0,
                properties={"Reason": "EventBridgeFailure"},
            )
            return {
                "statusCode": 500,
                "headers": {"Content-Type": "application/json"},
                "body": json.dumps(
                    {"error": "Failed to publish event to EventBridge"}
                ),
            }
    except Exception as e:
        print(f"Error publishing to EventBridge: {e}")
        emit_metric(
            "EventsRejected", 1.0, properties={"Reason": "EventBridgeException"}
        )
        return {
            "statusCode": 500,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"error": "Internal error dispatching event"}),
        }

    emit_metric(
        "EventsIngested",
        1.0,
        dimensions={
            "Service": "SOAR",
            "Type": event_type,
            "Severity": severity,
        },
    )
    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps({"status": "accepted", "event_id": event_id}),
    }
