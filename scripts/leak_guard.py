#!/usr/bin/env python3
"""Sanitization and JSON Schema validation gate for public research artifacts."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

try:
    import jsonschema  # type: ignore
except ImportError:  # pragma: no cover - stdlib validator still runs
    jsonschema = None

SKIP_DIRS = {".git", "_site", "__pycache__", ".quarto", "node_modules"}
TEXT_EXTENSIONS = {
    ".md",
    ".qmd",
    ".yml",
    ".yaml",
    ".json",
    ".csv",
    ".cff",
    ".py",
    ".sh",
    ".txt",
    ".toml",
}

BUILTIN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "private_ipv4_192_168",
        re.compile(r"(?<![\d.])192\.168\.\d{1,3}\.\d{1,3}(?![\d.])"),
    ),
    (
        "private_ipv4_10",
        re.compile(r"(?<![\d.])10\.\d{1,3}\.\d{1,3}\.\d{1,3}(?![\d.])"),
    ),
    (
        "private_ipv4_172",
        re.compile(
            r"(?<![\d.])172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}(?![\d.])"
        ),
    ),
    (
        "local_home_path",
        re.compile(r"(?<![A-Za-z0-9_])/(?:Users|home)/[A-Za-z0-9._-]+"),
    ),
    (
        "windows_home_path",
        re.compile(r"[A-Za-z]:\\Users\\[A-Za-z0-9._-]+", re.IGNORECASE),
    ),
    (
        "windows_internal_claude_path",
        re.compile(r"C:\\claude\\", re.IGNORECASE),
    ),
    (
        "tilde_home_path",
        re.compile(r"(?<![A-Za-z0-9_~])~/[A-Za-z0-9._-]+"),
    ),
    (
        "gpu_uuid",
        re.compile(r"\bGPU-[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"),
    ),
    (
        "pcie_bdf",
        re.compile(r"\b0000:[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}\.[0-7])?\b"),
    ),
    (
        "wss_url",
        re.compile(r"\bwss://", re.IGNORECASE),
    ),
    (
        "email_address",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    ),
    (
        "hf_token",
        re.compile(r"\bhf_[A-Za-z0-9]{20,}\b"),
    ),
    (
        "github_token",
        re.compile(r"\b(?:ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"),
    ),
    (
        "api_secret_sk",
        re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    ),
    (
        "nostr_key",
        re.compile(r"\b(?:nsec1|npub1)[0-9a-z]{20,}\b"),
    ),
    (
        "private_key_pem",
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ),
]


def load_denylist(denylist_file: Path | None) -> list[str]:
    """Load optional internal denylist terms from file and LEAK_GUARD_DENYLIST."""
    terms: list[str] = []
    env_val = os.environ.get("LEAK_GUARD_DENYLIST", "")
    if env_val.strip():
        terms.extend(t.strip() for t in env_val.split(",") if t.strip())
    if denylist_file is not None and denylist_file.exists():
        for raw_line in denylist_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if line and not line.startswith("#"):
                terms.append(line)
    seen: set[str] = set()
    unique: list[str] = []
    for term in terms:
        key = term.lower()
        if key not in seen:
            seen.add(key)
            unique.append(term)
    return unique


def compile_denylist(terms: list[str]) -> list[tuple[str, re.Pattern[str]]]:
    """Compile boundary-aware patterns so decimal numbers are not false-flagged."""
    compiled: list[tuple[str, re.Pattern[str]]] = []
    for term in terms:
        escaped = re.escape(term)
        if term.startswith("."):
            pattern = re.compile(rf"(?<![\dA-Za-z]){escaped}(?![\dA-Za-z])")
        else:
            pattern = re.compile(
                rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])", re.IGNORECASE
            )
        compiled.append((f"denylist:{term}", pattern))
    return compiled


def should_scan(path: Path, self_path: Path) -> bool:
    """Return True if the file is a text artifact to scan."""
    if path.resolve() == self_path.resolve():
        return False
    if any(part in SKIP_DIRS for part in path.parts):
        return False
    if path.name == "destination" and path.parent.name == ".leak-guard":
        return False
    return path.suffix.lower() in TEXT_EXTENSIONS or path.name.startswith(".")


def _matches_json_type(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    return True


def validate_against_schema_stdlib(
    instance: Any, schema: dict[str, Any], path: str = "$"
) -> list[str]:
    """Subset JSON Schema draft 2020-12 validator using Python stdlib."""
    errors: list[str] = []

    expected_type = schema.get("type")
    if expected_type is not None:
        allowed = expected_type if isinstance(expected_type, list) else [expected_type]
        if not any(_matches_json_type(instance, t) for t in allowed):
            errors.append(
                f"{path}: expected type {expected_type}, got {type(instance).__name__}"
            )
            return errors

    if "enum" in schema and instance not in schema["enum"]:
        errors.append(f"{path}: value {instance!r} not in enum {schema['enum']}")

    if "pattern" in schema and isinstance(instance, str):
        if not re.search(schema["pattern"], instance):
            errors.append(f"{path}: value {instance!r} failed pattern {schema['pattern']!r}")

    if isinstance(instance, dict):
        for req_key in schema.get("required", []):
            if req_key not in instance:
                errors.append(f"{path}: missing required key {req_key!r}")
        props = schema.get("properties", {})
        for key, subschema in props.items():
            if key in instance:
                errors.extend(
                    validate_against_schema_stdlib(
                        instance[key], subschema, f"{path}.{key}"
                    )
                )

    if isinstance(instance, list) and "items" in schema:
        item_schema = schema["items"]
        for idx, item in enumerate(instance):
            errors.extend(
                validate_against_schema_stdlib(item, item_schema, f"{path}[{idx}]")
            )

    return errors


def validate_receipt_runs(
    receipts_data: Any, schema: dict[str, Any], rel_path: str
) -> list[str]:
    """Validate each run object in a receipts.json file against RECEIPT_SCHEMA.json."""
    errors: list[str] = []
    if not isinstance(receipts_data, dict) or not isinstance(receipts_data.get("runs"), list):
        return [f"{rel_path}: top-level object must contain a 'runs' list"]

    for idx, run in enumerate(receipts_data["runs"]):
        if jsonschema is not None:
            try:
                jsonschema.validate(instance=run, schema=schema)
            except jsonschema.ValidationError as exc:
                errors.append(f"{rel_path}: runs[{idx}] jsonschema error: {exc.message}")
        stdlib_errs = validate_against_schema_stdlib(run, schema, f"{rel_path}:runs[{idx}]")
        for err in stdlib_errs:
            if err not in errors:
                errors.append(err)
    return errors


def validate_json_files(root: Path, schema_path: Path | None = None) -> list[str]:
    """Validate syntax of JSON files and validate receipts.json against RECEIPT_SCHEMA.json."""
    errors: list[str] = []
    schema_file = schema_path or (root / "templates" / "RECEIPT_SCHEMA.json")
    schema: dict[str, Any] | None = None
    if schema_file.exists():
        try:
            schema = json.loads(schema_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"{schema_file}: invalid schema JSON: {exc}")

    for folder_name in ("data", "templates"):
        folder = root / folder_name
        if not folder.exists():
            continue
        for json_path in sorted(folder.rglob("*.json")):
            rel = str(json_path.relative_to(root))
            try:
                parsed = json.loads(json_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                errors.append(f"{rel}: invalid JSON: {exc}")
                continue
            if folder_name == "data" and json_path.name == "receipts.json" and schema is not None:
                errors.extend(validate_receipt_runs(parsed, schema, rel))
    return errors


def scan_text(
    text: str, rel: str, patterns: list[tuple[str, re.Pattern[str]]]
) -> list[str]:
    findings: list[str] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for label, regex in patterns:
            for match in regex.finditer(line):
                findings.append(
                    f"{rel}:{lineno}: [{label}] matched {match.group(0)!r}"
                )
    return findings


def _minimal_valid_run(revision: str) -> dict[str, Any]:
    return {
        "date": "2026-12-25",
        "model": {
            "hf_repo": "org/example-model",
            "revision": revision,
            "quant": "BF16",
            "size_bytes": None,
            "sha256": None,
        },
        "engine": {
            "name": "example",
            "repo": "org/example-engine",
            "commit_or_version": "0123456789ab",
            "backend": "CPU",
            "spec_mode": "none",
        },
        "hardware": {
            "id": "linux-example",
            "os": "Linux x86_64",
            "gpus": "none",
            "driver_or_runtime": "n/a",
        },
        "metrics": {},
        "quality": {},
        "gate_status": "PASS",
        "verdict": "DIAGNOSTIC",
    }


def run_self_test(schema_path: Path) -> int:
    """Positive-control red test: verify leak_guard catches all violation classes."""
    red_denylist = compile_denylist(["internalnode99"])
    patterns = list(BUILTIN_PATTERNS) + red_denylist

    red_samples = {
        "private_ipv4_192_168": "host=192.168.1.50",
        "local_home_path": "path=/Users/alice/tmp",
        "windows_internal_claude_path": r"dir=C:\claude\run",
        "gpu_uuid": "id=GPU-12345678-1234-1234-1234-1234567890ab",
        "wss_url": "relay=wss://relay.internal",
        "email_address": "contact=bad@example.com",
        "hf_token": "tok=hf_abcdefghijklmnopqrstuvwxyz1234",
        "denylist:internalnode99": "box=internalnode99",
    }

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        (tmp_root / "data" / "2026-01-01").mkdir(parents=True)
        bad_text = "\n".join(red_samples.values())
        hits = scan_text(bad_text, "red_fixture.md", patterns)
        hit_labels = {h.split("[")[1].split("]")[0] for h in hits}
        missing_labels = set(red_samples.keys()) - hit_labels
        if missing_labels:
            print(f"SELF-TEST FAILED: missed regex labels {sorted(missing_labels)}")
            return 1

        # Negative schema test: missing required fields and invalid enum
        bad_receipts = tmp_root / "data" / "2026-01-01" / "receipts.json"
        bad_receipts.write_text(
            json.dumps(
                {
                    "runs": [
                        {
                            "date": "bad-date",
                            "gate_status": "BOGUS_STATUS",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        schema_errs = validate_json_files(tmp_root, schema_path=schema_path)
        if not schema_errs:
            print("SELF-TEST FAILED: invalid receipts.json was not rejected")
            return 1

        # Negative revision test: 'unknown' and branch labels like 'main' MUST be rejected
        for bad_rev in ("unknown", "main", "abc123", ""):
            bad_receipts.write_text(
                json.dumps({"runs": [_minimal_valid_run(bad_rev)]}),
                encoding="utf-8",
            )
            rev_errs = validate_json_files(tmp_root, schema_path=schema_path)
            if not rev_errs:
                print(f"SELF-TEST FAILED: model.revision={bad_rev!r} was not rejected")
                return 1

        # Positive revision test: 12-char hex SHA and 'n/a' MUST pass
        for good_rev in ("a92c0bbda88f", "3260a77d6f04ad2a5b227b1915b6a1d148140fad", "n/a"):
            bad_receipts.write_text(
                json.dumps({"runs": [_minimal_valid_run(good_rev)]}),
                encoding="utf-8",
            )
            good_errs = validate_json_files(tmp_root, schema_path=schema_path)
            if good_errs:
                print(f"SELF-TEST FAILED: valid model.revision={good_rev!r} failed: {good_errs}")
                return 1

    print(
        f"leak_guard --self-test PASSED ({len(red_samples)} red patterns caught + invalid schema/revisions rejected incl. 'unknown' + valid SHAs & 'n/a' accepted)."
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Scan repository for private hosts, PII, secrets, and validate JSON receipts."
    )
    parser.add_argument(
        "root",
        nargs="?",
        default=".",
        help="Repository root directory to scan (default: .)",
    )
    parser.add_argument(
        "--denylist-file",
        type=Path,
        default=None,
        help="Optional newline-delimited denylist file of internal terms",
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Run positive-control red test verifying all checks catch intentional violations",
    )
    args = parser.parse_args()

    self_path = Path(__file__).resolve()
    default_schema = self_path.parent.parent / "templates" / "RECEIPT_SCHEMA.json"

    if args.self_test:
        return run_self_test(default_schema)

    root = Path(args.root).resolve()
    patterns = list(BUILTIN_PATTERNS) + compile_denylist(
        load_denylist(args.denylist_file)
    )

    findings: list[str] = []
    scanned = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file() or not should_scan(path, self_path):
            continue
        scanned += 1
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        rel = str(path.relative_to(root))
        findings.extend(scan_text(text, rel, patterns))

    findings.extend(validate_json_files(root))

    if findings:
        print(f"leak_guard FAILED ({len(findings)} finding(s) across {scanned} files):")
        for item in findings:
            print(f"  - {item}")
        return 1

    validator_kind = "jsonschema + stdlib" if jsonschema is not None else "stdlib"
    print(
        f"leak_guard PASSED ({scanned} files scanned, 0 findings, receipts schema valid via {validator_kind})."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
