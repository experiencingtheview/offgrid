#!/usr/bin/env python3
"""Deployment provenance shared by release staging and production checks.

The record is intentionally small.  It binds a deployed site bundle to the
source commit, the exact portable artifact, the release workflow run that
produced the bundle, and the time that bundle was staged.  The required
``artifact_size`` lets the checker reject a wrong-sized ZIP.
It is written into the site's public assets as ``deployment.json`` and served
by ``/version``.

The record is not a signature.  The artifact and its signed release manifest are
verified separately; this record lets a post-deploy check prove that production
is serving the bundle that was verified for that release.
"""

from __future__ import annotations

import datetime as _datetime
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, Mapping

SCHEMA = "offgrid.site-deployment/1"
DEPLOYMENT_ASSET = "deployment.json"
STABLE_ARTIFACT = "offgrid-portable.zip"
ARTIFACT_RE = re.compile(r"^offgrid-portable-([0-9a-f]{64})\.zip$")
COMMIT_RE = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
DEPLOY_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
FIELDS = (
    "schema",
    "commit",
    "artifact_sha256",
    "artifact_size",
    "deploy_id",
    "deployed_at",
)


class ProvenanceError(ValueError):
    """A deployment provenance record is missing, malformed, or unsafe."""


def utc_now() -> str:
    """Return the canonical UTC timestamp used by the site and checks."""
    return _datetime.datetime.now(_datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def normalise_timestamp(value: Any) -> str:
    """Accept the canonical UTC timestamp used by the site."""
    if not isinstance(value, str) or not TIMESTAMP_RE.fullmatch(value.strip()):
        raise ProvenanceError(
            "deployed_at must be a UTC timestamp like 2026-11-23T12:34:56Z"
        )
    text = value.strip()
    try:
        _datetime.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise ProvenanceError("deployed_at must be a valid UTC timestamp") from exc
    return text


def default_deploy_id() -> str:
    """Use the CI run identity when available, otherwise a local marker."""
    run_id = os.environ.get("GITHUB_RUN_ID", "").strip()
    if run_id:
        attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "").strip() or "1"
        return f"{run_id}-{attempt}"
    return os.environ.get("DEPLOY_ID", "").strip() or "local"


def valid_artifact_size(value: Any) -> bool:
    """True for the positive integer size required by the release record."""
    return not isinstance(value, bool) and isinstance(value, int) and value > 0


def build(
    *,
    commit: str,
    artifact_sha256: str,
    artifact_size: int,
    deploy_id: str,
    deployed_at: str,
) -> Dict[str, Any]:
    """Build and validate a provenance record."""
    commit_text = str(commit).strip().lower()
    if not COMMIT_RE.fullmatch(commit_text):
        raise ProvenanceError(
            "commit must be exactly 40 or 64 lowercase hexadecimal characters"
        )
    digest = str(artifact_sha256).strip().lower()
    if not SHA256_RE.fullmatch(digest):
        raise ProvenanceError("artifact_sha256 must be a 64-character SHA-256")
    identifier = str(deploy_id).strip()
    if not DEPLOY_ID_RE.fullmatch(identifier):
        raise ProvenanceError(
            "deploy_id must be a short identifier using letters, digits, . _ : or -"
        )
    if not valid_artifact_size(artifact_size):
        raise ProvenanceError("artifact_size must be a positive integer")
    return {
        "schema": SCHEMA,
        "commit": commit_text,
        "artifact_sha256": digest,
        "artifact_size": artifact_size,
        "deploy_id": identifier,
        "deployed_at": normalise_timestamp(deployed_at),
    }


def validate(record: Any) -> Dict[str, Any]:
    """Validate a record and return its canonical required fields."""
    if not isinstance(record, Mapping):
        raise ProvenanceError("deployment provenance must be an object")
    missing = [field for field in FIELDS if field not in record]
    if missing:
        raise ProvenanceError(
            "deployment provenance is missing " + ", ".join(missing)
        )
    if record["schema"] != SCHEMA:
        raise ProvenanceError(
            f"deployment provenance schema must be {SCHEMA!r}"
        )
    return build(
        commit=record["commit"],
        artifact_sha256=record["artifact_sha256"],
        artifact_size=record["artifact_size"],
        deploy_id=record["deploy_id"],
        deployed_at=record["deployed_at"],
    )


def read_deployment(path: Path) -> Dict[str, Any]:
    """Read and validate a provenance JSON file."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ProvenanceError(f"could not read deployment provenance {path}: {exc}") from exc
    return validate(data)


def artifact_name(digest: str) -> str:
    """Return the content-addressed site name for a portable artifact."""
    text = str(digest).strip().lower()
    if not SHA256_RE.fullmatch(text):
        raise ProvenanceError("artifact digest must be a 64-character SHA-256")
    return f"offgrid-portable-{text}.zip"


def is_artifact(name: str) -> bool:
    """True for the stable download name and any content-addressed copy."""
    text = str(name)
    return text == STABLE_ARTIFACT or bool(ARTIFACT_RE.fullmatch(text))


def compare(expected: Mapping[str, Any], actual: Mapping[str, Any]) -> None:
    """Raise if any required provenance field disagrees."""
    want = validate(expected)
    got = validate(actual)
    problems = [
        f"{field}: expected {want[field]!r}, got {got[field]!r}"
        for field in FIELDS
        if want[field] != got[field]
    ]
    if problems:
        raise ProvenanceError("deployment provenance mismatch: " + "; ".join(problems))
