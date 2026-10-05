output "ingest_url" {
  description = "API Gateway endpoint URL for posting security events"
  value       = "${aws_apigatewayv2_stage.default.invoke_url}events"
}

output "ingest_key_command" {
  description = "AWS CLI command to retrieve the ingest API key from SSM"
  value       = "aws ssm get-parameter --name ${aws_ssm_parameter.ingest_key.name} --with-decryption --query Parameter.Value --output text --region ${var.aws_region}${var.aws_profile != null ? " --profile ${var.aws_profile}" : ""}"
}

output "lab_commands_queue_url" {
  description = "URL of the SQS lab-commands queue"
  value       = aws_sqs_queue.lab_commands.url
}

output "dlq_url" {
  description = "URL of the Dead Letter Queue"
  value       = aws_sqs_queue.dlq.url
}

output "events_table" {
  description = "DynamoDB events table name"
  value       = aws_dynamodb_table.events.name
}
