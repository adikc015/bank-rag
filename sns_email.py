import os
from pathlib import Path

import boto3
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

AWS_REGION = os.getenv("AWS_REGION", "ap-south-1")
AWS_ACCESS_KEY_ID = os.getenv("AWS_ACCESS_KEY_ID", "")
AWS_SECRET_ACCESS_KEY = os.getenv("AWS_SECRET_ACCESS_KEY", "")
TOPIC_ARN = os.getenv("SNS_TOPIC_ARN", "")

client_kwargs = {"region_name": AWS_REGION}
if AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY:
    client_kwargs["aws_access_key_id"] = AWS_ACCESS_KEY_ID
    client_kwargs["aws_secret_access_key"] = AWS_SECRET_ACCESS_KEY

sns = boto3.client("sns", **client_kwargs)

def send_email(message, subject="Bank Alert"):
    if not TOPIC_ARN:
        return {"Error": "SNS_TOPIC_ARN is not configured"}

    response = sns.publish(
        TopicArn=TOPIC_ARN,
        Message=message,
        Subject=subject
    )
    return response