# Innovatech Serverless SOAR - Verification & Test Log

**Date:** 2026-10-05  
**Environment:** AWS (`eu-central-1`)  
**Deployment Path:** `innovatech/aws`  
**Target Email:** `584909@student.fontys.nl` (Confirmed)

---

## 1. Stack Endpoints & Resources

- **API Gateway Ingest URL:** `https://w8n1xyf3l7.execute-api.eu-central-1.amazonaws.com/events`
- **SSM API Key Parameter:** `/soar/ingest_api_key` (`SecureString`)
- **EventBridge Custom Bus:** `innovatech-soar-bus`
- **DynamoDB Audit Table:** `innovatech-soar-events` (TTL attribute: `ttl`)
- **SNS Topic:** `arn:aws:sns:eu-central-1:505610409016:innovatech-soar-alerts`
- **SQS Lab Commands Queue:** `https://sqs.eu-central-1.amazonaws.com/505610409016/innovatech-soar-lab-commands`
- **SQS Dead Letter Queue (DLQ):** `https://sqs.eu-central-1.amazonaws.com/505610409016/innovatech-soar-dlq`
- **CloudWatch Alarm:** `innovatech-soar-dlq-depth` (`ApproximateNumberOfMessagesVisible >= 1`)

---

## 2. Test Execution & Results

### Test 1: Authentication & Authorization (HTTP 401)
- **Objective:** Verify reject of requests with missing or invalid `x-soar-key` header.
- **Command:**
  ```bash
  curl -s -i -X POST https://w8n1xyf3l7.execute-api.eu-central-1.amazonaws.com/events \
    -H "Content-Type: application/json" \
    -H "x-soar-key: invalid-key" \
    -d '{"type": "port_scan", "severity": "low"}'
  ```
- **Result:**
  - `HTTP/1.1 401 Unauthorized`
  - Response body: `{"error": "Unauthorized"}`
  - Metric emitted: `EventsRejected` (`Reason: Unauthorized`)

---

### Test 2: Input Validation (HTTP 400)
- **Objective:** Verify rejection of invalid severity values.
- **Command:**
  ```bash
  curl -s -i -X POST https://w8n1xyf3l7.execute-api.eu-central-1.amazonaws.com/events \
    -H "Content-Type: application/json" \
    -H "x-soar-key: <VALID_KEY>" \
    -d '{"type": "port_scan", "severity": "super_critical"}'
  ```
- **Result:**
  - `HTTP/1.1 400 Bad Request`
  - Response body: `{"error": "Bad Request: invalid severity 'super_critical'. Must be one of: ['critical', 'high', 'low', 'medium']"}`
  - Metric emitted: `EventsRejected` (`Reason: InvalidSeverity`)

---

### Test 3: Normal Security Event Storage (DynamoDB Audit Trail)
- **Objective:** Verify storage of standard alerts into DynamoDB with TTL.
- **Command:**
  ```bash
  curl -s -X POST https://w8n1xyf3l7.execute-api.eu-central-1.amazonaws.com/events \
    -H "Content-Type: application/json" \
    -H "x-soar-key: <VALID_KEY>" \
    -d '{"type": "login_failure", "severity": "medium", "source_ip": "192.168.1.50", "description": "Failed password attempt"}'
  ```
- **Result:**
  - `HTTP/1.1 200 OK` (`event_id: f09b7571-d60b-444f-94ca-829ef6232d8d`)
  - Event stored in DynamoDB table `innovatech-soar-events`:
    ```json
    {
      "event_id": {"S": "f09b7571-d60b-444f-94ca-829ef6232d8d"},
      "type": {"S": "login_failure"},
      "severity": {"S": "medium"},
      "source_ip": {"S": "192.168.1.50"},
      "timestamp": {"N": "1791186930"},
      "ttl": {"N": "1793778930"}
    }
    ```
  - Metric emitted: `EventsIngested`, `ActionSucceeded` (`Action: Store`)

---

### Test 4: High Severity Alert Notification (SNS Email)
- **Objective:** Verify EventBridge routes high/critical alerts to `notify` Lambda to publish to SNS.
- **Command:**
  ```bash
  curl -s -X POST https://w8n1xyf3l7.execute-api.eu-central-1.amazonaws.com/events \
    -H "Content-Type: application/json" \
    -H "x-soar-key: <VALID_KEY>" \
    -d '{"type": "malware_detected", "severity": "high", "source_ip": "10.0.0.99", "file": "/tmp/ransom.sh"}'
  ```
- **Result:**
  - `HTTP/1.1 200 OK`
  - Lambda `innovatech-soar-notify` triggered and executed in 254ms.
  - Published alert to SNS topic `innovatech-soar-alerts` subscribed by `584909@student.fontys.nl`.
  - Metric emitted: `ActionSucceeded` (`Action: Notify`)

---

### Test 5: Automated Response Routing (`lab-commands` SQS Queue)
- **Objective:** Verify EventBridge rule pattern match on `ssh_bruteforce` with `source_ip` and Input Transformer.
- **Command:**
  ```bash
  curl -s -X POST https://w8n1xyf3l7.execute-api.eu-central-1.amazonaws.com/events \
    -H "Content-Type: application/json" \
    -H "x-soar-key: <VALID_KEY>" \
    -d '{"type": "ssh_bruteforce", "severity": "high", "source_ip": "203.0.113.88", "target_user": "root", "attempts": 15}'
  ```
- **Result:**
  - Message received from SQS queue `innovatech-soar-lab-commands`:
    ```json
    {
      "action": "block_ip",
      "source_ip": "203.0.113.88",
      "event_id": "17914c1a-22f8-59cf-c221-25a77bfb1f91"
    }
    ```
  - Quoting in `input_template` verified valid JSON formatting.

---

### Test 6: Design-for-Failure (Fault Injection & DLQ Capture)
- **Objective:** Validate retry backoff, asynchronous failure destination routing to DLQ, and alarm trigger.
- **Procedure:**
  1. Injected configuration error by modifying `innovatech-soar-store` environment variable `EVENTS_TABLE_NAME` to `innovatech-soar-events-INVALID`.
  2. Ingested a test event: `{"type": "test_failure_scenario", "severity": "low"}`.
  3. `store` Lambda threw an `AccessDeniedException` / table error.
  4. Monitored execution: Lambda retried the event (`approximateInvokeCount: 2`).
  5. After retry was exhausted (`condition: RetriesExhausted`), AWS Lambda automatically routed the payload to the Dead Letter Queue (`innovatech-soar-dlq`).
  6. Captured DLQ message:
     ```json
     {
       "version": "1.0",
       "requestContext": {
         "functionArn": "arn:aws:lambda:eu-central-1:505610409016:function:innovatech-soar-store:$LATEST",
         "condition": "RetriesExhausted",
         "approximateInvokeCount": 2
       },
       "requestPayload": {
         "detail": {
           "type": "test_failure_scenario",
           "severity": "low"
         }
       },
       "responsePayload": {
         "errorMessage": "An error occurred (AccessDeniedException)..."
       }
     }
     ```
  7. Restored `EVENTS_TABLE_NAME` back to `innovatech-soar-events` and confirmed function updated cleanly.
  8. Verified CloudWatch Alarm `innovatech-soar-dlq-depth` alert dispatch.

---

## 3. CloudWatch Metrics Verification

Metrics verified in namespace **`Innovatech/SOAR`** using CloudWatch Embedded Metric Format (EMF):
1. **`EventsIngested`** (Dimensions: `Service`, `Type`, `Severity`)
2. **`EventsRejected`** (Dimensions: `Service`)
3. **`ActionSucceeded`** (Dimensions: `Service`, `Action: Notify` & `Action: Store`)
4. **`ActionFailed`** (Dimensions: `Service`, `Action: Store`)
