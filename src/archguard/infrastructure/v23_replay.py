"""Provider-free V2.3 structured response replay over owned synthetic workspaces."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path

from archguard.domain.canonical import canonical_json
from archguard.infrastructure.artifact_io import atomic_write
from archguard.infrastructure.json_codec import unique_object
from archguard.infrastructure.providers.openai_structured_outputs import (
    validate_openai_structured_outputs_schema,
)
from archguard.infrastructure.v2_evidence import validate_source_free

SCHEMA_VERSION = "archguard.patch-response/v2.3"
MAX_PATCH_BYTES = 64_000
CONTRACT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["schema_version", "outcome", "patch", "changed_paths"],
    "properties": {
        "schema_version": {"type": "string", "enum": [SCHEMA_VERSION]},
        "outcome": {"type": "string", "enum": ["PATCH", "NO_PATCH"]},
        "patch": {"type": "string"},
        "changed_paths": {"type": "array", "items": {"type": "string"}},
    },
}


class ReplayClassification(StrEnum):
    RESPONSE_INCOMPLETE = "RESPONSE_INCOMPLETE"
    PROVIDER_REFUSAL = "PROVIDER_REFUSAL"
    RESPONSE_SCHEMA_INVALID = "RESPONSE_SCHEMA_INVALID"
    PATCH_EXTRACTION_FAILED = "PATCH_EXTRACTION_FAILED"
    PATCH_SYNTAX_INVALID = "PATCH_SYNTAX_INVALID"
    PATCH_POLICY_REJECTED = "PATCH_POLICY_REJECTED"
    PATCH_APPLICATION_FAILED = "PATCH_APPLICATION_FAILED"
    TEST_FAILURE = "TEST_FAILURE"
    ARCHITECTURE_VIOLATION = "ARCHITECTURE_VIOLATION"
    SUCCESSFUL_REPAIR = "SUCCESSFUL_REPAIR"


@dataclass(frozen=True)
class ReplayResult:
    schema: str
    classification: str
    reached_application: bool
    reached_evaluator: bool
    reached_architecture: bool
    response_bytes: int
    patch_bytes: int
    diagnostic_fingerprint: str


def contract_fingerprint() -> str:
    return hashlib.sha256(canonical_json(CONTRACT)).hexdigest()


def replay(fixture: Path, workspace: Path, output: Path) -> ReplayResult:
    raw = fixture.read_bytes()
    try:
        data = json.loads(raw, object_pairs_hook=unique_object)
    except (ValueError, UnicodeDecodeError):
        return _write(output, "RESPONSE_SCHEMA_INVALID", False, False, False, len(raw), 0)
    if not isinstance(data, dict) or canonical_json(data) != raw:
        return _write(output, "RESPONSE_SCHEMA_INVALID", False, False, False, len(raw), 0)
    state = data.get("response_state", "COMPLETED")
    if state.startswith("INCOMPLETE"):
        return _write(output, "RESPONSE_INCOMPLETE", False, False, False, len(raw), 0)
    if state == "REFUSAL":
        return _write(output, "PROVIDER_REFUSAL", False, False, False, len(raw), 0)
    response = data.get("response")
    if not isinstance(response, dict) or set(response) != {
        "schema_version",
        "outcome",
        "patch",
        "changed_paths",
    }:
        return _write(output, "RESPONSE_SCHEMA_INVALID", False, False, False, len(raw), 0)
    if (
        response["schema_version"] != SCHEMA_VERSION
        or response["outcome"] not in {"PATCH", "NO_PATCH"}
        or not isinstance(response["patch"], str)
        or not isinstance(response["changed_paths"], list)
    ):
        return _write(output, "RESPONSE_SCHEMA_INVALID", False, False, False, len(raw), 0)
    patch = response["patch"]
    paths = response["changed_paths"]
    if response["outcome"] == "NO_PATCH":
        return _write(
            output, "PATCH_EXTRACTION_FAILED", False, False, False, len(raw), len(patch.encode())
        )
    if not patch:
        return _write(output, "PATCH_EXTRACTION_FAILED", False, False, False, len(raw), 0)
    if len(patch.encode()) > MAX_PATCH_BYTES or len(paths) != len(set(paths)):
        return _write(
            output, "PATCH_POLICY_REJECTED", False, False, False, len(raw), len(patch.encode())
        )
    match = re.fullmatch(
        r"--- a/([^\n]+)\n\+\+\+ b/([^\n]+)\n@@ -1 \+1 @@\n-([^\n]*)\n\+([^\n]*)\n?", patch
    )
    if not match:
        return _write(
            output, "PATCH_SYNTAX_INVALID", False, False, False, len(raw), len(patch.encode())
        )
    oldpath, newpath, old, new = match.groups()
    if (
        oldpath != newpath
        or paths != [oldpath]
        or oldpath.startswith("/")
        or ".." in Path(oldpath).parts
        or oldpath.startswith((".git/", "secrets/"))
    ):
        return _write(
            output, "PATCH_POLICY_REJECTED", False, False, False, len(raw), len(patch.encode())
        )
    target = (workspace / oldpath).resolve()
    try:
        target.relative_to(workspace.resolve())
    except ValueError:
        return _write(
            output, "PATCH_POLICY_REJECTED", False, False, False, len(raw), len(patch.encode())
        )
    if target.is_symlink():
        return _write(
            output, "PATCH_POLICY_REJECTED", False, False, False, len(raw), len(patch.encode())
        )
    try:
        current = target.read_text()
    except OSError:
        return _write(
            output, "PATCH_APPLICATION_FAILED", True, False, False, len(raw), len(patch.encode())
        )
    if current != old + "\n":
        return _write(
            output, "PATCH_APPLICATION_FAILED", True, False, False, len(raw), len(patch.encode())
        )
    target.write_text(new + "\n")
    if data.get("expected_content") != new:
        return _write(output, "TEST_FAILURE", True, True, False, len(raw), len(patch.encode()))
    if data.get("architecture_allowed") is not True:
        return _write(
            output, "ARCHITECTURE_VIOLATION", True, True, True, len(raw), len(patch.encode())
        )
    return _write(output, "SUCCESSFUL_REPAIR", True, True, True, len(raw), len(patch.encode()))


def _write(
    output: Path,
    classification: str,
    application: bool,
    evaluator: bool,
    architecture: bool,
    response_bytes: int,
    patch_bytes: int,
) -> ReplayResult:
    fp = hashlib.sha256(
        canonical_json(
            {
                "classification": classification,
                "response_bytes": response_bytes,
                "patch_bytes": patch_bytes,
            }
        )
    ).hexdigest()
    result = ReplayResult(
        "archguard.v2.3-replay-result/v1",
        classification,
        application,
        evaluator,
        architecture,
        response_bytes,
        patch_bytes,
        fp,
    )
    value = asdict(result)
    validate_source_free(value)
    atomic_write(output, canonical_json(value))
    return result


def validate_contract() -> None:
    validate_openai_structured_outputs_schema(CONTRACT)
