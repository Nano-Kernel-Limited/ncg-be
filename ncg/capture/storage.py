"""
Object storage for stills and recordings.

Two rules that outlive Phase 1:

1. A still (or a recording) is NEVER read synchronously during a request.
   Callers get a presigned URL; the bytes go store-to-browser and never
   through Django. That is what lets the object store move to a state data
   centre without touching a view.
2. `purge_after` is enforced twice — by the bucket's own lifecycle rule and by
   ncg.capture.tasks.purge_expired_frames. Belt and braces, because a retention
   promise enforced in one place is a retention promise with one bug in it.

Two backends. `filesystem` is for development and demo data without MinIO
running at all — it makes the retention sweep real on a laptop. `minio` talks
S3 (MinIO is S3-compatible; nothing here is MinIO-specific beyond
`force_path_style`, which real S3 doesn't need but ignores harmlessly).
Choosing the backend is config, so nothing above this module knows which is
in use.
"""

import os
import shutil
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from django.conf import settings


def _config():
    return settings.OBJECT_STORAGE or {}


def backend():
    return _config().get("backend", "minio")


def bucket_for(region):
    return _config().get("buckets", {}).get(region, "ncg-stills")


# --------------------------------------------------------------- filesystem

def _root(region):
    root = Path(_config().get("root", "/tmp/ncg-stills")) / bucket_for(region)
    root.mkdir(parents=True, exist_ok=True)
    return root


def _path(region, object_key):
    # object_key is server-generated, never client-supplied, but a traversal
    # here would write outside the bucket — so it is checked anyway.
    target = (_root(region) / object_key).resolve()
    if not str(target).startswith(str(_root(region).resolve())):
        raise ValueError(f"object key escapes its bucket: {object_key}")
    return target


def _fs_put(region, object_key, data):
    path = _path(region, object_key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return str(path)


def _fs_delete(region, object_key):
    """Idempotent: a purge that runs twice must not fail the second time."""
    try:
        os.remove(_path(region, object_key))
        return True
    except FileNotFoundError:
        return False


# --------------------------------------------------------------------- s3

# One client, built once — not per call. Config never changes mid-process,
# and re-signing a boto3 session on every request is pure overhead.
_s3_client = None


def _s3():
    global _s3_client
    if _s3_client is None:
        cfg = _config()
        _s3_client = boto3.client(
            "s3",
            endpoint_url=cfg.get("endpoint_url"),
            aws_access_key_id=cfg.get("access_key_id"),
            aws_secret_access_key=cfg.get("secret_access_key"),
            region_name=cfg.get("region", "us-east-1"),
            use_ssl=cfg.get("use_ssl", True),
            # MinIO (and this endpoint being a bare host:port with no DNS
            # wildcard for subdomains) can't do virtual-hosted-style bucket
            # addressing — path style is what makes both work.
            config=Config(s3={"addressing_style": "path"}),
        )
    return _s3_client


def _ensure_bucket(bucket):
    """
    Buckets are not provisioned out of band — the first write to a region
    creates its bucket. Idempotent: MinIO answers 409 for a bucket this same
    account already owns, which is not a failure.
    """
    try:
        _s3().head_bucket(Bucket=bucket)
    except ClientError:
        try:
            _s3().create_bucket(Bucket=bucket)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code not in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
                raise


def _s3_put(region, object_key, data):
    bucket = bucket_for(region)
    _ensure_bucket(bucket)
    _s3().put_object(Bucket=bucket, Key=object_key, Body=data)
    return f"s3://{bucket}/{object_key}"


def _s3_delete(region, object_key):
    """S3 DELETE is already idempotent — a missing key is not an error."""
    _s3().delete_object(Bucket=bucket_for(region), Key=object_key)
    return True


# ------------------------------------------------------------------- public

def presigned_put(region, object_key, expires_seconds=120):
    if backend() == "filesystem":
        return f"file://{_path(region, object_key)}"
    bucket = bucket_for(region)
    _ensure_bucket(bucket)
    return _s3().generate_presigned_url(
        "put_object", Params={"Bucket": bucket, "Key": object_key}, ExpiresIn=expires_seconds,
    )


def presigned_get(region, object_key, expires_seconds=300):
    if backend() == "filesystem":
        return f"file://{_path(region, object_key)}"
    return _s3().generate_presigned_url(
        "get_object", Params={"Bucket": bucket_for(region), "Key": object_key}, ExpiresIn=expires_seconds,
    )


def put_object(region, object_key, data):
    if backend() == "filesystem":
        return _fs_put(region, object_key, data)
    return _s3_put(region, object_key, data)


def delete_object(region, object_key):
    if backend() == "filesystem":
        return _fs_delete(region, object_key)
    return _s3_delete(region, object_key)


def open_object(region, object_key):
    """
    A real, open, seekable file handle — for the filesystem backend only,
    where there is nowhere else to stream from. Against `minio` this is never
    reached: `presigned_get` hands out a URL and the bytes go store-to-browser
    directly, per the rule at the top of this file. Recordings uploaded
    straight from LiveKit Egress via its own S3 output never pass through
    this module's write path at all — this function exists for the
    filesystem-backend dev case and for reading a still Django itself wrote.
    """
    if backend() == "filesystem":
        return open(_path(region, object_key), "rb")
    raise NotImplementedError("the minio backend serves reads via presigned_get, not open_object")


def usage_bytes(region):
    """Total bytes held for a region — what the retention sweep is shrinking."""
    if backend() == "filesystem":
        root = _root(region)
        return sum(f.stat().st_size for f in root.rglob("*") if f.is_file())
    bucket = bucket_for(region)
    total = 0
    paginator = _s3().get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket):
        total += sum(obj["Size"] for obj in page.get("Contents", []))
    return total


def reset(region):
    """Development only. Empties a bucket — objects, not the bucket itself."""
    if backend() == "filesystem":
        shutil.rmtree(_root(region), ignore_errors=True)
        return
    bucket = bucket_for(region)
    paginator = _s3().get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket):
        keys = [{"Key": obj["Key"]} for obj in page.get("Contents", [])]
        if keys:
            _s3().delete_objects(Bucket=bucket, Delete={"Objects": keys})
