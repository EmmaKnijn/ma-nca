#!/usr/bin/env python3
"""Innovatech SOAR Lab-Side Response Agent.

Runs inside the on-premises lab network behind NAT. Polls the AWS SQS
lab-commands queue (outbound HTTPS only) and executes automated response actions
such as blocking attacker IPs on the local firewall.
"""

import argparse
import json
import logging
import os
import signal
import subprocess
import sys
import time
import boto3
from botocore.exceptions import ClientError

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [lab-agent] %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
logger = logging.getLogger("lab-agent")

RUNNING = True


def signal_handler(signum, frame):
    global RUNNING
    logger.info("Received termination signal (%s). Shutting down...", signum)
    RUNNING = False


signal.signal(signal.SIGINT, signal_handler)
signal.signal(signal.SIGTERM, signal_handler)


class FirewallManager:
    """Manages host firewall rules (iptables/nftables) or simulated fallback."""

    def __init__(self, simulate: bool = False, state_file: str = "blocked_ips.json"):
        self.simulate = simulate
        self.state_file = state_file
        self.blocked_ips = self._load_state()

    def _load_state(self) -> set:
        if os.path.exists(self.state_file):
            try:
                with open(self.state_file, "r") as f:
                    return set(json.load(f))
            except Exception as e:
                logger.warning("Failed to load state file %s: %e", self.state_file, e)
        return set()

    def _save_state(self):
        try:
            with open(self.state_file, "w") as f:
                json.dump(sorted(list(self.blocked_ips)), f, indent=2)
        except Exception as e:
            logger.error("Failed to save state file %s: %s", self.state_file, e)

    def block_ip(self, ip: str) -> bool:
        """Blocks an IP via iptables or records it in simulation mode."""
        if not ip or ip == "n/a":
            logger.error("Cannot block invalid IP: '%s'", ip)
            return False

        if ip in self.blocked_ips:
            logger.info("IP %s is already in blocklist. Skipping duplicate rule.", ip)
            return True

        if self.simulate or os.geteuid() != 0:
            if os.geteuid() != 0 and not self.simulate:
                logger.warning("Non-root user detected. Running firewall in simulation mode.")
            logger.info("[FIREWALL-SIMULATION] Blocked inbound traffic from IP: %s", ip)
            self.blocked_ips.add(ip)
            self._save_state()
            return True

        # Attempt to block via iptables
        try:
            check_cmd = ["iptables", "-C", "INPUT", "-s", ip, "-j", "DROP"]
            res = subprocess.run(check_cmd, capture_output=True)
            if res.returncode != 0:
                add_cmd = ["iptables", "-I", "INPUT", "1", "-s", ip, "-j", "DROP"]
                subprocess.run(add_cmd, check=True, capture_output=True)
                logger.info("[IPTABLES] Successfully inserted DROP rule for IP: %s", ip)
            else:
                logger.info("[IPTABLES] Rule already exists for IP: %s", ip)

            self.blocked_ips.add(ip)
            self._save_state()
            return True
        except Exception as e:
            logger.error("Failed to execute iptables command for %s: %s", ip, e)
            return False


def run_agent(queue_url: str, region: str, profile: str = None, simulate: bool = False, poll_interval: int = 20):
    session_kwargs = {"region_name": region}
    if profile:
        session_kwargs["profile_name"] = profile

    session = boto3.Session(**session_kwargs)
    sqs = session.client("sqs")
    firewall = FirewallManager(simulate=simulate)

    logger.info("Lab Agent started. Polling queue: %s (Region: %s, Simulate: %s)", queue_url, region, simulate)

    while RUNNING:
        try:
            response = sqs.receive_message(
                QueueUrl=queue_url,
                MaxNumberOfMessages=5,
                WaitTimeSeconds=poll_interval,  # Long-poll up to 20 seconds
            )

            messages = response.get("Messages", [])
            if not messages:
                continue

            for msg in messages:
                body_raw = msg.get("Body", "")
                receipt_handle = msg.get("ReceiptHandle")

                try:
                    payload = json.loads(body_raw)
                except Exception as e:
                    logger.error("Failed to parse message body '%s': %s", body_raw, e)
                    continue

                action = payload.get("action")
                source_ip = payload.get("source_ip")
                event_id = payload.get("event_id", "unknown")

                logger.info("Processing command - Action: '%s', IP: '%s', EventId: '%s'", action, source_ip, event_id)

                success = False
                if action == "block_ip":
                    success = firewall.block_ip(source_ip)
                else:
                    logger.warning("Unrecognized action '%s'. Discarding message.", action)
                    success = True

                if success and receipt_handle:
                    sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=receipt_handle)
                    logger.info("Deleted processed message %s from SQS", msg.get("MessageId"))

        except ClientError as e:
            logger.error("AWS ClientError while communicating with SQS: %s", e)
            time.sleep(5)
        except Exception as e:
            logger.error("Unexpected error in poll loop: %s", e)
            time.sleep(5)

    logger.info("Lab Agent stopped gracefully.")


def main():
    parser = argparse.ArgumentParser(description="Innovatech SOAR Lab-Side Command Agent")
    parser.add_argument("--queue-url", required=True, help="URL of the SQS lab-commands queue")
    parser.add_argument("--region", default="eu-central-1", help="AWS region (default: eu-central-1)")
    parser.add_argument("--profile", default="awsuser", help="AWS CLI profile name (default: awsuser)")
    parser.add_argument("--simulate", action="store_true", help="Simulate firewall changes instead of modifying iptables")
    parser.add_argument("--poll-interval", type=int, default=10, help="SQS long-poll wait time in seconds (max 20)")

    args = parser.parse_args()
    run_agent(
        queue_url=args.queue_url,
        region=args.region,
        profile=args.profile,
        simulate=args.simulate,
        poll_interval=args.poll_interval,
    )


if __name__ == "__main__":
    main()
