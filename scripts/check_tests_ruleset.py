#!/usr/bin/env python3
"""Compare the live "Tests" ruleset with the required check list.

``REQUIRED_CHECKS`` in ``scripts/apply_tests_ruleset.py`` is kept aligned with
the job names in ``.github/workflows/tests.yml`` by the offline test suite.
This script checks the one thing those tests cannot: the ruleset GitHub
actually enforces.

It is read-only and exits non-zero when the ruleset is missing, inactive, not
strict, no longer targets the default branch, or requires a different set of
checks than ``REQUIRED_CHECKS``. Run it before tagging a release and after
changing either the workflow or the ruleset.

Usage:
    GITHUB_TOKEN=... python3 scripts/check_tests_ruleset.py
    GITHUB_TOKEN=... python3 scripts/check_tests_ruleset.py --repo owner/name --json

The token needs Administration read access to repository rulesets. Applying a
change needs Administration read and write and stays with
``scripts/apply_tests_ruleset.py``.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.apply_tests_ruleset import (  # noqa: E402
    REQUIRED_CHECKS,
    RULESET_NAME,
    validate_repository,
    repository_from_origin,
    request,
)


class RulesetError(ValueError):
    """The live ruleset response is missing or malformed."""


def required_checks(ruleset: Mapping[str, Any]) -> tuple[List[str], bool]:
    """Return the live ruleset's required contexts and strict policy."""
    rules = ruleset.get("rules")
    if not isinstance(rules, list):
        raise RulesetError("the live ruleset has no rules; inspect it on GitHub")
    for rule in rules:
        if not isinstance(rule, Mapping) or rule.get("type") != "required_status_checks":
            continue
        parameters = rule.get("parameters")
        if not isinstance(parameters, Mapping):
            raise RulesetError("required_status_checks has no parameters")
        entries = parameters.get("required_status_checks")
        if not isinstance(entries, list):
            raise RulesetError(
                "required_status_checks has no required_status_checks list"
            )
        contexts: List[str] = []
        for entry in entries:
            if not isinstance(entry, Mapping) or not isinstance(
                entry.get("context"), str
            ):
                raise RulesetError("a required status check has no context")
            contexts.append(str(entry["context"]))
        return contexts, bool(parameters.get("strict_required_status_checks_policy"))
    raise RulesetError("the live ruleset has no required_status_checks rule")


def _matches_default_branch(pattern: str, default_branch: str) -> bool:
    if not default_branch:
        return False
    if pattern in ("~DEFAULT_BRANCH", "~ALL"):
        return True
    ref = f"refs/heads/{default_branch}"
    return pattern in (default_branch, ref) or fnmatch.fnmatchcase(ref, pattern)


def _targets_default_branch(ruleset: Mapping[str, Any], default_branch: str) -> bool:
    conditions = ruleset.get("conditions")
    ref_name = conditions.get("ref_name") if isinstance(conditions, Mapping) else None
    if not isinstance(ref_name, Mapping):
        return False
    include = ref_name.get("include")
    exclude = ref_name.get("exclude", [])
    if not isinstance(include, list) or not include:
        return False
    if not isinstance(exclude, list):
        return False
    if any(_matches_default_branch(str(item), default_branch) for item in exclude):
        return False
    return any(_matches_default_branch(str(item), default_branch) for item in include)


def ruleset_drift(
    ruleset: Mapping[str, Any],
    *,
    default_branch: str = "",
) -> Dict[str, Any]:
    """Compare ``REQUIRED_CHECKS`` with a live ruleset detail response."""
    expected = sorted(set(REQUIRED_CHECKS))
    live, strict = required_checks(ruleset)
    missing = sorted(set(expected) - set(live))
    extra = sorted(set(live) - set(expected))
    problems: List[str] = []
    if missing:
        problems.append(
            "the live ruleset is missing required checks: " + ", ".join(missing)
        )
    if extra:
        problems.append(
            "the live ruleset requires checks that are not in REQUIRED_CHECKS: "
            + ", ".join(extra)
        )
    if not strict:
        problems.append(
            "the live ruleset does not require branches to be up to date "
            "(strict_required_status_checks_policy)"
        )
    enforcement = str(ruleset.get("enforcement") or "")
    if enforcement != "active":
        problems.append(
            f"ruleset enforcement is {enforcement or 'missing'}, not active"
        )
    target = ruleset.get("target")
    if target not in (None, "branch"):
        problems.append(f"ruleset target is {target!r}, not a branch ruleset")
    if not _targets_default_branch(ruleset, default_branch):
        problems.append(
            f"the ruleset does not target the default branch {default_branch!r}"
        )

    return {
        "ok": not problems,
        "expected": expected,
        "live": sorted(set(live)),
        "missing": missing,
        "extra": extra,
        "strict_required_status_checks_policy": strict,
        "enforcement": enforcement,
        "target": target,
        "problems": problems,
    }


def _find_ruleset(listed: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(listed, list):
        raise RulesetError("GitHub returned an unexpected ruleset list")
    for item in listed:
        if (
            isinstance(item, dict)
            and item.get("name") == RULESET_NAME
            and item.get("target") in (None, "branch")
        ):
            return item
    return None


def _print_report(report: Mapping[str, Any], repo: str, ruleset_id: Any) -> None:
    if report["ok"]:
        print(
            f"verified the {RULESET_NAME} ruleset for {repo} (id {ruleset_id}): "
            f"{len(report['expected'])} required checks match"
        )
        return
    print(
        f"the {RULESET_NAME} ruleset for {repo} (id {ruleset_id}) has drifted "
        f"from REQUIRED_CHECKS:",
        file=sys.stderr,
    )
    for problem in report["problems"]:
        print(f"  - {problem}", file=sys.stderr)
    print(
        "Run scripts/apply_tests_ruleset.py with a token that can administer "
        "rulesets to apply the current list.",
        file=sys.stderr,
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compare the live Tests ruleset with REQUIRED_CHECKS."
    )
    parser.add_argument(
        "--repo", default="", help="OWNER/REPO (default: the origin remote)"
    )
    parser.add_argument("--json", action="store_true", help="machine-readable result")
    args = parser.parse_args(argv)

    try:
        repo = (
            validate_repository(args.repo)
            if args.repo
            else repository_from_origin()
        )
    except ValueError as exc:
        raise SystemExit(
            f"could not determine the repository: {exc}. Pass --repo OWNER/REPO."
        )

    token = os.environ.get("GITHUB_TOKEN", "").strip() or os.environ.get(
        "GH_TOKEN", ""
    ).strip()
    if not token:
        raise SystemExit(
            "set GITHUB_TOKEN or GH_TOKEN to a token with Administration read "
            "access to repository rulesets"
        )

    repository = request("GET", f"/repos/{repo}", token)
    if not isinstance(repository, dict):
        raise SystemExit(f"GitHub returned an unexpected repository response for {repo}")
    default_branch = str(repository.get("default_branch") or "")
    listed = request("GET", f"/repos/{repo}/rulesets?per_page=100", token)
    try:
        existing = _find_ruleset(listed)
    except RulesetError as exc:
        raise SystemExit(str(exc)) from exc
    if existing is None:
        print(
            f"no {RULESET_NAME!r} ruleset is applied to {repo}; run "
            "scripts/apply_tests_ruleset.py",
            file=sys.stderr,
        )
        return 1
    ruleset_id = existing.get("id")
    if ruleset_id is None:
        raise SystemExit(
            f"ruleset {RULESET_NAME!r} has no id; inspect it on GitHub"
        )
    detail = request("GET", f"/repos/{repo}/rulesets/{ruleset_id}", token)
    if not isinstance(detail, dict):
        raise SystemExit(f"GitHub returned an unexpected ruleset response for {repo}")

    try:
        report = ruleset_drift(detail, default_branch=default_branch)
    except RulesetError as exc:
        print(f"ruleset check failed: {exc}", file=sys.stderr)
        return 1

    report["repo"] = repo
    report["ruleset_id"] = ruleset_id
    url = detail.get("html_url")
    if url:
        report["ruleset_url"] = str(url)

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        _print_report(report, repo, ruleset_id)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
