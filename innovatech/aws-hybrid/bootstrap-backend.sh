#!/usr/bin/env bash
set -euo pipefail

# Configuration
REGION="${1:-eu-central-1}"
PROFILE="${2:-awsuser}"
BUCKET_NAME="${3:-innovatech-tfstate-eu-central-1}"
TABLE_NAME="${4:-innovatech-tflock}"

AWS_CMD=(aws --region "$REGION")
if [ -n "$PROFILE" ] && [ "$PROFILE" != "null" ]; then
    AWS_CMD+=(--profile "$PROFILE")
fi

echo "Bootstrapping Terraform remote state backend in $REGION..."

# 1. Create S3 bucket if it doesn't exist
if "${AWS_CMD[@]}" s3api head-bucket --bucket "$BUCKET_NAME" 2>/dev/null; then
    echo "S3 bucket $BUCKET_NAME already exists."
else
    echo "Creating S3 bucket $BUCKET_NAME..."
    if [ "$REGION" = "us-east-1" ]; then
        "${AWS_CMD[@]}" s3api create-bucket --bucket "$BUCKET_NAME"
    else
        "${AWS_CMD[@]}" s3api create-bucket --bucket "$BUCKET_NAME" \
            --create-bucket-configuration LocationConstraint="$REGION"
    fi

    # Enable versioning
    "${AWS_CMD[@]}" s3api put-bucket-versioning --bucket "$BUCKET_NAME" \
        --versioning-configuration Status=Enabled

    # Enable default AES256 server-side encryption
    "${AWS_CMD[@]}" s3api put-bucket-encryption --bucket "$BUCKET_NAME" \
        --server-side-encryption-configuration '{
            "Rules": [{
                "ApplyServerSideEncryptionByDefault": {
                    "SSEAlgorithm": "AES256"
                }
            }]
        }'

    # Block public access
    "${AWS_CMD[@]}" s3api put-public-access-block --bucket "$BUCKET_NAME" \
        --public-access-block-configuration '{
            "BlockPublicAcls": true,
            "IgnorePublicAcls": true,
            "BlockPublicPolicy": true,
            "RestrictPublicBuckets": true
        }'
    echo "S3 bucket $BUCKET_NAME configured."
fi

# 2. Create DynamoDB locking table if it doesn't exist
if "${AWS_CMD[@]}" dynamodb describe-table --table-name "$TABLE_NAME" 2>/dev/null; then
    echo "DynamoDB lock table $TABLE_NAME already exists."
else
    echo "Creating DynamoDB table $TABLE_NAME..."
    "${AWS_CMD[@]}" dynamodb create-table \
        --table-name "$TABLE_NAME" \
        --attribute-definitions AttributeName=LockID,AttributeType=S \
        --key-schema AttributeName=LockID,KeyType=HASH \
        --billing-mode PAY_PER_REQUEST
    echo "Waiting for table creation..."
    "${AWS_CMD[@]}" dynamodb wait table-exists --table-name "$TABLE_NAME"
    echo "DynamoDB table $TABLE_NAME created."
fi

echo "Terraform S3 backend bootstrap complete."
