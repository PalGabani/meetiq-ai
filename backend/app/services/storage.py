from pathlib import Path

import boto3
from botocore.exceptions import BotoCoreError
from botocore.exceptions import ClientError

from app.core.config import settings


class StorageUnavailable(Exception):
    pass


def _client(endpoint: str | None = None):
    return boto3.client(
        "s3",
        endpoint_url=endpoint or settings.s3_endpoint,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
        region_name="us-east-1",
    )


def _ensure_bucket(client):
    try:
        client.head_bucket(Bucket=settings.s3_bucket)
    except ClientError as exc:
        response = exc.response
        code = response.get("Error", {}).get("Code")
        status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        if code not in {"404", "NoSuchBucket", "NotFound"} and status != 404:
            raise
        client.create_bucket(Bucket=settings.s3_bucket)


def store_audio(object_key: str, file_path: Path, content_type: str) -> None:
    try:
        client = _client()
        _ensure_bucket(client)
        with file_path.open("rb") as audio_file:
            client.put_object(
                Bucket=settings.s3_bucket,
                Key=object_key,
                Body=audio_file,
                ContentType=content_type,
            )
    except BotoCoreError as exc:
        raise StorageUnavailable("Private audio storage is unavailable") from exc


def delete_audio(object_key: str) -> None:
    try:
        _client().delete_object(Bucket=settings.s3_bucket, Key=object_key)
    except BotoCoreError as exc:
        raise StorageUnavailable("Private audio storage is unavailable") from exc


def playback_url(object_key: str, expires_seconds: int = 300) -> str:
    try:
        return _client(settings.s3_public_endpoint).generate_presigned_url(
            "get_object",
            Params={"Bucket": settings.s3_bucket, "Key": object_key},
            ExpiresIn=expires_seconds,
        )
    except BotoCoreError as exc:
        raise StorageUnavailable("Private audio storage is unavailable") from exc
