#!/usr/bin/env python3
"""Innovatech SOAR Simulated Monitored Workstation.

Simulates an on-premises workstation or server detecting security events
(e.g., SSH brute force attempts from an external IP) and shipping them
to the cloud SOAR ingest API over HTTPS.
"""

import argparse
import json
import logging
import random
import time
import urllib.error
import urllib.request
import boto3

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [workstation-sim] %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
logger = logging.getLogger("workstation-sim")


def fetch_api_key_from_ssm(param_name: str = "/soar/ingest_api_key", region: str = "eu-central-1", profile: str = "awsuser") -> str:
    """Helper to fetch the current API key from SSM Parameter Store."""
    session_kwargs = {"region_name": region}
    if profile:
        session_kwargs["profile_name"] = profile
    session = boto3.Session(**session_kwargs)
    ssm = session.client("ssm")
    resp = ssm.get_parameter(Name=param_name, WithDecryption=True)
    return resp["Parameter"]["Value"]


def generate_event(event_type: str, severity: str, source_ip: str = None, host_id: str = "lab-workstation-01") -> dict:
    if not source_ip:
        # Generate a realistic public IP
        source_ip = f"198.51.100.{random.randint(10, 250)}"

    payload = {
        "type": event_type,
        "severity": severity,
        "source_ip": source_ip,
        "host_id": host_id,
        "log_source": "auth.log",
        "timestamp": int(time.time()),
    }

    if event_type == "ssh_bruteforce":
        payload.update({
            "target_user": "root",
            "failed_attempts": random.randint(8, 30),
            "target_port": 22,
            "message": f"Failed password for invalid user root from {source_ip} port 49210 ssh2",
        })
    elif event_type == "port_scan":
        payload.update({
            "scanned_ports": [22, 80, 443, 3306, 5432, 8080],
            "syn_packets": random.randint(50, 200),
        })

    return payload


def send_event(endpoint: str, api_key: str, payload: dict) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=data,
        headers={
            "Content-Type": "application/json",
            "x-soar-key": api_key,
            "User-Agent": "Innovatech-Workstation-Agent/1.0",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read().decode("utf-8")
            return {"status_code": resp.status, "body": json.loads(body)}
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8")
        return {"status_code": e.code, "error": body}
    except Exception as e:
        return {"status_code": 0, "error": str(e)}


def main():
    parser = argparse.ArgumentParser(description="Simulate monitored workstation security events")
    parser.add_argument("--endpoint", default="https://w8n1xyf3l7.execute-api.eu-central-1.amazonaws.com/events", help="API Gateway Ingest URL")
    parser.add_argument("--api-key", default=None, help="Shared secret x-soar-key (if omitted, fetched from SSM)")
    parser.add_argument("--type", default="ssh_bruteforce", help="Event type (default: ssh_bruteforce)")
    parser.add_argument("--severity", default="high", choices=["low", "medium", "high", "critical"], help="Severity")
    parser.add_argument("--source-ip", default=None, help="Source attacker IP (default: random 198.51.100.x)")
    parser.add_argument("--host-id", default="lab-node-workstation-01", help="Monitored host identifier")
    parser.add_argument("--count", type=int, default=1, help="Number of events to generate")
    parser.add_argument("--interval", type=float, default=2.0, help="Seconds between events")
    parser.add_argument("--region", default="eu-central-1", help="AWS Region (for SSM key fetch)")
    parser.add_argument("--profile", default="awsuser", help="AWS CLI profile (for SSM key fetch)")

    args = parser.parse_args()

    api_key = args.api_key
    if not api_key:
        logger.info("Fetching API key from SSM Parameter Store...")
        api_key = fetch_api_key_from_ssm(region=args.region, profile=args.profile)
        logger.info("Successfully fetched API key from SSM.")

    logger.info("Shipping %d event(s) to %s...", args.count, args.endpoint)

    for i in range(args.count):
        event_payload = generate_event(
            event_type=args.type,
            severity=args.severity,
            source_ip=args.source_ip,
            host_id=args.host_id,
        )
        logger.info("[%d/%d] Emitting %s event for source IP %s...", i + 1, args.count, args.type, event_payload["source_ip"])
        res = send_event(args.endpoint, api_key, event_payload)
        logger.info("Response [%d]: %s", res.get("status_code"), res.get("body") or res.get("error"))

        if i < args.count - 1:
            time.sleep(args.interval)

    logger.info("Event generation complete.")


if __name__ == "__main__":
    main()
