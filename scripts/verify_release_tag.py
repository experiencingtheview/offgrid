#!/usr/bin/env python3
"""Verify that a release tag is signed and points at a commit on the main branch.

The release workflow runs this before it builds anything.  A release tag must be
an annotated tag whose signature GitHub reports as verified, and its commit must
be the checked-out commit and an ancestor of the default branch.  A tag pushed
from an unmerged branch, a lightweight tag, an unsigned annotated tag, or a tag
whose signer GitHub does not recognise is refused.

GitHub is the signature verifier because the workflow already runs there and the
signer's key is associated with their GitHub account.  ``--verification-json``
exists for offline tests and for inspecting a saved API response; production
uses the ``GITHUB_TOKEN`` and ``GITHUB_REPOSITORY`` environment variables.

Usage:
    python3 scripts/verify_release_tag.py v0.1.0 \
        --base-ref refs/remotes/origin/main
    python3 scripts/verify_release_tag.py v0.1.0 \
        --verification-json /tmp/tag-verification.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

API_URL = "https://api.github.com"
TAG_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._+~-]{0,127}$")
SIGNATURE_HEADER = re.compile(r"^gpgsig(?:-sha256)? ", re.MULTILINE)


class TagError(RuntimeError):
    """The tag is missing, unsigned, unverified, or not on the main branch."""


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    completed = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and completed.returncode != 0:
        detail = completed.stderr.strip() or completed.stdout.strip()
        raise TagError(detail or f"git {' '.join(args)} failed")
    return completed


def _git_output(repo: Path, *args: str) -> str:
    return _git(repo, *args).stdout.strip()


def _tag_object(repo: Path, tag: str) -> str:
    """Return the annotated tag object name, rejecting lightweight tags."""
    if not TAG_RE.fullmatch(tag):
        raise TagError(f"invalid release tag name: {tag!r}")
    annotated = _git(repo, "rev-parse", "--verify", f"refs/tags/{tag}^{{tag}}", check=False)
    if annotated.returncode == 0:
        return annotated.stdout.strip()
    exists = _git(repo, "rev-parse", "--verify", f"refs/tags/{tag}", check=False)
    if exists.returncode == 0:
        raise TagError(
            f"tag {tag!r} is lightweight; create an annotated signed tag with "
            "`git tag -s`"
        )
    raise TagError(f"tag {tag!r} does not exist")


def _check_signature_marker(repo: Path, tag_object: str) -> None:
    body = _git_output(repo, "cat-file", "-p", tag_object)
    ssh_signed = (
        "-----BEGIN SSH SIGNATURE-----" in body
        and "-----END SSH SIGNATURE-----" in body
    )
    if not SIGNATURE_HEADER.search(body) and not ssh_signed:
        raise TagError(
            "the tag has no signature; create an annotated signed tag with "
            "`git tag -s`"
        )


def _base_ref(repo: Path, ref: str) -> str:
    completed = _git(repo, "rev-parse", "--verify", ref, check=False)
    if completed.returncode != 0:
        raise TagError(
            f"base ref {ref!r} is not available; fetch the default branch first "
            "(for example `git fetch origin main:refs/remotes/origin/main`)"
        )
    return completed.stdout.strip()


def _verification_from_json(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TagError(f"could not read tag verification JSON {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise TagError("tag verification JSON must be an object")
    verification = data.get("verification", data)
    if not isinstance(verification, dict):
        raise TagError("tag verification JSON has no verification object")
    return verification


def _github_verification(repository: str, tag_object: str, token: str) -> Dict[str, Any]:
    if not repository:
        raise TagError(
            "GITHUB_REPOSITORY is not set; pass --repo-slug or use "
            "--verification-json"
        )
    if not token:
        raise TagError(
            "GITHUB_TOKEN is not set; the signed-tag gate needs it to ask GitHub "
            "for tag verification"
        )
    encoded = urllib.parse.quote(repository, safe="/")
    request = urllib.request.Request(
        f"{API_URL}/repos/{encoded}/git/tags/{tag_object}",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + token,
            "User-Agent": "OffGridReleaseTag/1.0",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace").strip()
        raise TagError(
            f"GitHub could not read tag object {tag_object}: HTTP {exc.code}: "
            f"{detail[:300]}"
        ) from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise TagError(f"could not ask GitHub about tag object {tag_object}: {exc}") from exc
    if not isinstance(data, dict):
        raise TagError("GitHub returned an unexpected tag response")
    verification = data.get("verification")
    if not isinstance(verification, dict):
        raise TagError("GitHub returned no verification for the tag object")
    return verification


def verify_tag(
    repo: Path,
    tag: str,
    base_ref: str,
    *,
    verification: Optional[Dict[str, Any]] = None,
    repository: str = "",
    token: str = "",
) -> Dict[str, Any]:
    """Check a tag and return a JSON-serialisable verification record."""
    repo = Path(repo)
    tag_object = _tag_object(repo, tag)
    _check_signature_marker(repo, tag_object)

    commit = _git_output(repo, "rev-parse", f"refs/tags/{tag}^{{commit}}")
    head = _git_output(repo, "rev-parse", "HEAD")
    if head != commit:
        raise TagError(
            f"HEAD {head} is not the tagged commit {commit}; check out the tag "
            "before building"
        )

    base = _base_ref(repo, base_ref)
    ancestor = _git(repo, "merge-base", "--is-ancestor", commit, base, check=False)
    if ancestor.returncode == 1:
        raise TagError(
            f"tag commit {commit} is not an ancestor of {base_ref}; release tags "
            "must point at a commit on the default branch"
        )
    if ancestor.returncode != 0:
        detail = ancestor.stderr.strip() or ancestor.stdout.strip()
        raise TagError(detail or f"could not check {base_ref} ancestry")

    checked = verification
    if checked is None:
        checked = _github_verification(repository, tag_object, token)
    if checked.get("verified") is not True:
        reason = str(checked.get("reason") or "not verified")
        raise TagError(f"GitHub did not verify the tag signature: {reason}")

    return {
        "tag": tag,
        "tag_object": tag_object,
        "commit": commit,
        "base_ref": base_ref,
        "base_commit": base,
        "verified": True,
        "reason": str(checked.get("reason") or ""),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag", help="release tag, for example v0.1.0")
    parser.add_argument("--repo", default=".", help="repository checkout")
    parser.add_argument(
        "--base-ref",
        default="refs/remotes/origin/main",
        help="default-branch ref the tagged commit must belong to",
    )
    parser.add_argument(
        "--verification-json",
        default="",
        help="saved GitHub tag verification JSON instead of an API request",
    )
    parser.add_argument(
        "--repo-slug",
        default=os.environ.get("GITHUB_REPOSITORY", ""),
        help="OWNER/REPO for the GitHub API (default: GITHUB_REPOSITORY)",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable result")
    args = parser.parse_args(argv)

    try:
        verification = (
            _verification_from_json(Path(args.verification_json))
            if args.verification_json
            else None
        )
        report = verify_tag(
            Path(args.repo),
            args.tag,
            args.base_ref,
            verification=verification,
            repository=args.repo_slug,
            token=os.environ.get("GITHUB_TOKEN", ""),
        )
    except (OSError, TagError) as exc:
        print(f"release tag gate failed: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(
            f"verified signed tag {report['tag']} at {report['commit']} "
            f"on {report['base_ref']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
