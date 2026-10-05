data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

# ==============================================================================
# Archive: Pack Lambda source files at the zip root
# ==============================================================================
data "archive_file" "soar_lambda" {
  type        = "zip"
  output_path = "${path.module}/soar_lambda.zip"

  source {
    content  = file("${path.module}/soar/ingest.py")
    filename = "ingest.py"
  }
  source {
    content  = file("${path.module}/soar/notify.py")
    filename = "notify.py"
  }
  source {
    content  = file("${path.module}/soar/store.py")
    filename = "store.py"
  }
  source {
    content  = file("${path.module}/soar/metrics.py")
    filename = "metrics.py"
  }
}

# ==============================================================================
# Secret: Ingest API Shared Secret in SSM Parameter Store
# ==============================================================================
resource "random_password" "ingest_key" {
  length  = 32
  special = false
}

resource "aws_ssm_parameter" "ingest_key" {
  name        = "/soar/ingest_api_key"
  description = "Shared secret x-soar-key header for SOAR ingest endpoint"
  type        = "SecureString"
  value       = random_password.ingest_key.result
}

# ==============================================================================
# SQS Queues: Dead Letter Queue (DLQ) & Lab Commands
# ==============================================================================
resource "aws_sqs_queue" "dlq" {
  name                      = "innovatech-soar-dlq"
  message_retention_seconds = 1209600 # 14 days
}

resource "aws_sqs_queue" "lab_commands" {
  name                      = "innovatech-soar-lab-commands"
  message_retention_seconds = 86400 # 1 day
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq.arn
    maxReceiveCount     = 3
  })
}

# ==============================================================================
# SQS Queue Policies: Allow EventBridge & Lambda Failure Destinations
# ==============================================================================
resource "aws_sqs_queue_policy" "lab_commands" {
  queue_url = aws_sqs_queue.lab_commands.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AllowEventBridgeSendMessage"
        Effect    = "Allow"
        Principal = { Service = "events.amazonaws.com" }
        Action    = "sqs:SendMessage"
        Resource  = aws_sqs_queue.lab_commands.arn
        Condition = {
          ArnEquals = {
            "aws:SourceArn" = aws_cloudwatch_event_rule.ssh_bruteforce.arn
          }
        }
      }
    ]
  })
}

resource "aws_sqs_queue_policy" "dlq" {
  queue_url = aws_sqs_queue.dlq.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AllowEventBridgeDLQ"
        Effect    = "Allow"
        Principal = { Service = "events.amazonaws.com" }
        Action    = "sqs:SendMessage"
        Resource  = aws_sqs_queue.dlq.arn
        Condition = {
          ArnLike = {
            "aws:SourceArn" = "arn:aws:events:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:rule/${aws_cloudwatch_event_bus.soar.name}/*"
          }
        }
      },
      {
        Sid    = "AllowLambdaAsyncFailureDestinations"
        Effect = "Allow"
        Principal = {
          AWS = [
            aws_iam_role.notify_lambda.arn,
            aws_iam_role.store_lambda.arn
          ]
        }
        Action   = "sqs:SendMessage"
        Resource = aws_sqs_queue.dlq.arn
      }
    ]
  })
}

# ==============================================================================
# DynamoDB: Audit Trail with TTL (Pay-per-request, 0 hourly cost)
# ==============================================================================
resource "aws_dynamodb_table" "events" {
  name         = "innovatech-soar-events"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "event_id"

  attribute {
    name = "event_id"
    type = "S"
  }

  ttl {
    attribute_name = "ttl"
    enabled        = true
  }
}

# ==============================================================================
# SNS: Security Alert Notifications
# ==============================================================================
resource "aws_sns_topic" "alerts" {
  name = "innovatech-soar-alerts"
}

resource "aws_sns_topic_subscription" "email" {
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.notification_email
}

# ==============================================================================
# EventBridge: Custom SOAR Event Bus
# ==============================================================================
resource "aws_cloudwatch_event_bus" "soar" {
  name = "innovatech-soar-bus"
}

# ==============================================================================
# IAM Roles & Policies for Lambda Functions
# ==============================================================================
data "aws_iam_policy_document" "lambda_assume_role" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

# 1. Ingest Lambda IAM
resource "aws_iam_role" "ingest_lambda" {
  name               = "innovatech-soar-ingest-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

resource "aws_iam_role_policy_attachment" "ingest_basic_execution" {
  role       = aws_iam_role.ingest_lambda.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_policy" "ingest_permissions" {
  name        = "innovatech-soar-ingest-policy"
  description = "Allows ingest Lambda to fetch SSM parameter and publish to EventBridge"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "SSMGetParameter"
        Effect = "Allow"
        Action = [
          "ssm:GetParameter",
          "ssm:GetParameters"
        ]
        Resource = aws_ssm_parameter.ingest_key.arn
      },
      {
        Sid      = "KMSDecryptDefaultSSM"
        Effect   = "Allow"
        Action   = "kms:Decrypt"
        Resource = "*"
      },
      {
        Sid      = "EventBridgePutEvents"
        Effect   = "Allow"
        Action   = "events:PutEvents"
        Resource = aws_cloudwatch_event_bus.soar.arn
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "ingest_permissions" {
  role       = aws_iam_role.ingest_lambda.name
  policy_arn = aws_iam_policy.ingest_permissions.arn
}

# 2. Notify Lambda IAM
resource "aws_iam_role" "notify_lambda" {
  name               = "innovatech-soar-notify-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

resource "aws_iam_role_policy_attachment" "notify_basic_execution" {
  role       = aws_iam_role.notify_lambda.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_policy" "notify_permissions" {
  name        = "innovatech-soar-notify-policy"
  description = "Allows notify Lambda to publish to SNS and send to DLQ"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "SNSPublish"
        Effect   = "Allow"
        Action   = "sns:Publish"
        Resource = aws_sns_topic.alerts.arn
      },
      {
        Sid      = "SQSSendMessageDLQ"
        Effect   = "Allow"
        Action   = "sqs:SendMessage"
        Resource = aws_sqs_queue.dlq.arn
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "notify_permissions" {
  role       = aws_iam_role.notify_lambda.name
  policy_arn = aws_iam_policy.notify_permissions.arn
}

# 3. Store Lambda IAM
resource "aws_iam_role" "store_lambda" {
  name               = "innovatech-soar-store-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

resource "aws_iam_role_policy_attachment" "store_basic_execution" {
  role       = aws_iam_role.store_lambda.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_policy" "store_permissions" {
  name        = "innovatech-soar-store-policy"
  description = "Allows store Lambda to write to DynamoDB and send to DLQ"

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "DynamoDBWrite"
        Effect = "Allow"
        Action = [
          "dynamodb:PutItem",
          "dynamodb:GetItem"
        ]
        Resource = aws_dynamodb_table.events.arn
      },
      {
        Sid      = "SQSSendMessageDLQ"
        Effect   = "Allow"
        Action   = "sqs:SendMessage"
        Resource = aws_sqs_queue.dlq.arn
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "store_permissions" {
  role       = aws_iam_role.store_lambda.name
  policy_arn = aws_iam_policy.store_permissions.arn
}

# ==============================================================================
# Lambda Functions
# ==============================================================================
resource "aws_lambda_function" "ingest" {
  function_name    = "innovatech-soar-ingest"
  role             = aws_iam_role.ingest_lambda.arn
  runtime          = "python3.11"
  handler          = "ingest.handler"
  filename         = data.archive_file.soar_lambda.output_path
  source_code_hash = data.archive_file.soar_lambda.output_base64sha256
  timeout          = 10

  environment {
    variables = {
      EVENT_BUS_NAME      = aws_cloudwatch_event_bus.soar.name
      SOAR_KEY_PARAM_NAME = aws_ssm_parameter.ingest_key.name
    }
  }

  depends_on = [
    aws_iam_role_policy_attachment.ingest_basic_execution,
    aws_iam_role_policy_attachment.ingest_permissions
  ]
}

resource "aws_lambda_function" "notify" {
  function_name    = "innovatech-soar-notify"
  role             = aws_iam_role.notify_lambda.arn
  runtime          = "python3.11"
  handler          = "notify.handler"
  filename         = data.archive_file.soar_lambda.output_path
  source_code_hash = data.archive_file.soar_lambda.output_base64sha256
  timeout          = 10

  environment {
    variables = {
      SNS_TOPIC_ARN = aws_sns_topic.alerts.arn
    }
  }

  depends_on = [
    aws_iam_role_policy_attachment.notify_basic_execution,
    aws_iam_role_policy_attachment.notify_permissions
  ]
}

resource "aws_lambda_function" "store" {
  function_name    = "innovatech-soar-store"
  role             = aws_iam_role.store_lambda.arn
  runtime          = "python3.11"
  handler          = "store.handler"
  filename         = data.archive_file.soar_lambda.output_path
  source_code_hash = data.archive_file.soar_lambda.output_base64sha256
  timeout          = 10

  environment {
    variables = {
      EVENTS_TABLE_NAME = aws_dynamodb_table.events.name
      TTL_DAYS          = tostring(var.event_ttl_days)
    }
  }

  depends_on = [
    aws_iam_role_policy_attachment.store_basic_execution,
    aws_iam_role_policy_attachment.store_permissions
  ]
}

# ==============================================================================
# Async Lambda Failure Destination Config (DLQ)
# Crucial: depends_on IAM policy attachments to avoid race conditions!
# ==============================================================================
resource "aws_lambda_function_event_invoke_config" "notify" {
  function_name          = aws_lambda_function.notify.function_name
  maximum_retry_attempts = 1

  destination_config {
    on_failure {
      destination = aws_sqs_queue.dlq.arn
    }
  }

  depends_on = [
    aws_iam_role_policy_attachment.notify_permissions,
    aws_sqs_queue_policy.dlq
  ]
}

resource "aws_lambda_function_event_invoke_config" "store" {
  function_name          = aws_lambda_function.store.function_name
  maximum_retry_attempts = 1

  destination_config {
    on_failure {
      destination = aws_sqs_queue.dlq.arn
    }
  }

  depends_on = [
    aws_iam_role_policy_attachment.store_permissions,
    aws_sqs_queue_policy.dlq
  ]
}

# ==============================================================================
# API Gateway HTTP API (Ingest Listener)
# ==============================================================================
resource "aws_apigatewayv2_api" "http_api" {
  name          = "innovatech-soar-api"
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.http_api.id
  name        = "$default"
  auto_deploy = true
}

resource "aws_apigatewayv2_integration" "ingest" {
  api_id                 = aws_apigatewayv2_api.http_api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.ingest.arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "post_events" {
  api_id    = aws_apigatewayv2_api.http_api.id
  route_key = "POST /events"
  target    = "integrations/${aws_apigatewayv2_integration.ingest.id}"
}

resource "aws_lambda_permission" "apigateway_ingest" {
  statement_id  = "AllowAPIGatewayInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.ingest.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.http_api.execution_arn}/*/*"
}

# ==============================================================================
# EventBridge Rules & Targets
# ==============================================================================

# Rule 1: High/Critical severity alerts -> notify Lambda
resource "aws_cloudwatch_event_rule" "high_severity" {
  name           = "innovatech-soar-high-severity"
  description    = "Route high and critical severity alerts to notify Lambda"
  event_bus_name = aws_cloudwatch_event_bus.soar.name

  event_pattern = jsonencode({
    source        = ["soar.ingest"]
    "detail-type" = ["SecurityAlert"]
    detail = {
      severity = ["high", "critical"]
    }
  })
}

resource "aws_cloudwatch_event_target" "high_severity_notify" {
  rule           = aws_cloudwatch_event_rule.high_severity.name
  event_bus_name = aws_cloudwatch_event_bus.soar.name
  arn            = aws_lambda_function.notify.arn

  dead_letter_config {
    arn = aws_sqs_queue.dlq.arn
  }
}

resource "aws_lambda_permission" "eventbridge_notify" {
  statement_id  = "AllowEventBridgeInvokeNotify"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.notify.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.high_severity.arn
}

# Rule 2: All alerts -> store Lambda (DynamoDB audit trail)
resource "aws_cloudwatch_event_rule" "all_alerts" {
  name           = "innovatech-soar-all-alerts"
  description    = "Store all incoming security alerts in DynamoDB audit table"
  event_bus_name = aws_cloudwatch_event_bus.soar.name

  event_pattern = jsonencode({
    source        = ["soar.ingest"]
    "detail-type" = ["SecurityAlert"]
  })
}

resource "aws_cloudwatch_event_target" "all_alerts_store" {
  rule           = aws_cloudwatch_event_rule.all_alerts.name
  event_bus_name = aws_cloudwatch_event_bus.soar.name
  arn            = aws_lambda_function.store.arn

  dead_letter_config {
    arn = aws_sqs_queue.dlq.arn
  }
}

resource "aws_lambda_permission" "eventbridge_store" {
  statement_id  = "AllowEventBridgeInvokeStore"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.store.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.all_alerts.arn
}

# Rule 3: SSH Bruteforce with source_ip -> SQS lab-commands queue
resource "aws_cloudwatch_event_rule" "ssh_bruteforce" {
  name           = "innovatech-soar-ssh-bruteforce"
  description    = "Route ssh_bruteforce events with source_ip to lab-commands queue"
  event_bus_name = aws_cloudwatch_event_bus.soar.name

  event_pattern = jsonencode({
    source        = ["soar.ingest"]
    "detail-type" = ["SecurityAlert"]
    detail = {
      type      = ["ssh_bruteforce"]
      source_ip = [{ exists = true }]
    }
  })
}

resource "aws_cloudwatch_event_target" "ssh_bruteforce_sqs" {
  rule           = aws_cloudwatch_event_rule.ssh_bruteforce.name
  event_bus_name = aws_cloudwatch_event_bus.soar.name
  arn            = aws_sqs_queue.lab_commands.arn

  dead_letter_config {
    arn = aws_sqs_queue.dlq.arn
  }

  input_transformer {
    input_paths = {
      ip = "$.detail.source_ip"
      id = "$.id"
    }
    input_template = "{\"action\": \"block_ip\", \"source_ip\": \"<ip>\", \"event_id\": \"<id>\"}"
  }
}

# ==============================================================================
# CloudWatch Alarm: DLQ Depth
# ==============================================================================
resource "aws_cloudwatch_metric_alarm" "dlq_depth" {
  alarm_name          = "innovatech-soar-dlq-depth"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 1
  metric_name         = "ApproximateNumberOfMessagesVisible"
  namespace           = "AWS/SQS"
  period              = 60
  statistic           = "Maximum"
  threshold           = 1
  alarm_description   = "Triggered when messages appear in the SOAR DLQ"
  alarm_actions       = [aws_sns_topic.alerts.arn]

  dimensions = {
    QueueName = aws_sqs_queue.dlq.name
  }
}
