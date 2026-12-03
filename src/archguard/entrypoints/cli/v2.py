"""Explicit commands for offline validation, fake dry-runs and authorized V2.2 execution."""

import json
from pathlib import Path
from typing import Annotated

import typer

from archguard.application.services.v2_execution import V2MicroPilotRunner
from archguard.domain.canonical import canonical_json
from archguard.domain.v2_execution import ExecutionResult, ProviderFailureRecord
from archguard.infrastructure.artifact_io import atomic_write
from archguard.infrastructure.v2_capability_freeze import import_capability_evidence
from archguard.infrastructure.v2_continuation import (
    AUTHORIZATION as CONTINUATION_AUTHORIZATION,
)
from archguard.infrastructure.v2_continuation import (
    load_continuation,
)
from archguard.infrastructure.v2_evidence import (
    AtomicCheckpointStore,
    import_evidence,
    load_checkpoint,
    validate_source_free,
    write_run_evidence,
)
from archguard.infrastructure.v2_protocol import FrozenProtocol, load_frozen_protocol
from archguard.infrastructure.v2_runtime import (
    CapabilityProbeFailure,
    DeterministicFakeProvider,
    FakePreparer,
    FakeProcessor,
    NoopCleanup,
    V2CapabilityProbe,
    V2OpenAIProvider,
    V2Workspace,
)
from archguard.infrastructure.v2_scientific_history import validate_frozen_scientific_history
from archguard.infrastructure.v23_replay import replay
from archguard.infrastructure.v23b_probe import check_only as v23b_check_only

app = typer.Typer(no_args_is_help=True)
AUTHORIZATION = CONTINUATION_AUTHORIZATION
CAPABILITY_PROBE_AUTHORIZATION = "AUTHORIZE_V2_PROVIDER_CAPABILITY_PROBE_OBSERVABILITY_FIX_1_CALL"


@app.command("patch-replay")
def patch_replay(
    fixture: Annotated[Path, typer.Option("--fixture")],
    workspace: Annotated[Path, typer.Option("--workspace")],
    output: Annotated[Path, typer.Option("--output")],
) -> None:
    """Replay one provider-free V2.3 fixture against an owned synthetic workspace."""
    result = replay(fixture, workspace, output)
    typer.echo(json.dumps({"classification": result.classification}, sort_keys=True))


@app.command("capability-probe-check-only")
def capability_probe_check_only(
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Validate the V2.3B proposal without credentials or outbound requests."""
    result = v23b_check_only(root)
    typer.echo(json.dumps(result.__dict__, sort_keys=True))


def _protocol(root: Path) -> FrozenProtocol:
    return load_frozen_protocol(root)


@app.command("protocol-validate")
def protocol_validate(root: Annotated[Path, typer.Option("--root")] = Path(".")) -> None:
    """Validate every frozen protocol binding without source or provider access."""
    protocol = _protocol(root)
    typer.echo(json.dumps({"status": "VALID", "fingerprint": protocol.fingerprint}, sort_keys=True))


@app.command("scientific-history-validate")
def scientific_history_validate(
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Validate the immutable source-free first scientific-run evidence."""
    validate_frozen_scientific_history(root)
    typer.echo("VALID")


@app.command("continuation-validate")
def continuation_validate(
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Validate the carried checkpoint and bounded continuation without provider access."""
    state = load_continuation(root)
    typer.echo(
        json.dumps(
            {
                "first_ordinal": state.ledger.next_ordinal,
                "fingerprint": state.protocol.fingerprint,
                "status": "VALID",
            },
            sort_keys=True,
        )
    )


@app.command("capability-freeze-import")
def capability_freeze_import(
    archive: Annotated[Path, typer.Argument()],
    destination: Annotated[Path, typer.Option("--destination")],
) -> None:
    """Validate and idempotently import the one-file capability artifact."""
    import_capability_evidence(archive, destination)
    typer.echo("FROZEN_SUPPORTED")


@app.command("dry-run")
def dry_run(
    output: Annotated[Path, typer.Option("--output")],
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Run all eight ordinals using deterministic source-free fakes."""
    protocol = _protocol(root)
    output.mkdir(parents=True, exist_ok=False)
    checkpoint = AtomicCheckpointStore(output / "checkpoint.json")
    provider = DeterministicFakeProvider()
    runner = V2MicroPilotRunner(
        FakePreparer(protocol.fairness_fingerprint),
        provider,
        FakeProcessor(),
        checkpoint,
        NoopCleanup(),
    )
    ledger, results, failures, cleaned = runner.run()
    archive = write_run_evidence(
        output,
        ledger,
        results,
        failures,
        protocol_fingerprint=protocol.fingerprint,
        fairness_fingerprint=protocol.fairness_fingerprint,
        cleanup_complete=cleaned,
    )
    typer.echo(json.dumps({"calls": len(provider.calls), "evidence": str(archive)}, sort_keys=True))


@app.command("execute")
def execute(
    output: Annotated[Path, typer.Option("--output")],
    authorization: Annotated[str, typer.Option("--authorization")],
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Execute one clean amended run after exact human authorization."""
    if authorization != AUTHORIZATION:
        raise typer.BadParameter("exact V2 micro-pilot authorization is required")
    continuation = load_continuation(root)
    protocol = continuation.protocol
    resolved_output = output.resolve()
    try:
        resolved_output.relative_to(protocol.root)
    except ValueError:
        pass
    else:
        raise typer.BadParameter("execution output must remain outside the analyzed repository")
    if resolved_output.is_symlink() or (
        resolved_output.exists()
        and (not resolved_output.is_dir() or any(resolved_output.iterdir()))
    ):
        raise typer.BadParameter("amended scientific execution requires an empty output directory")
    resolved_output.mkdir(parents=True, exist_ok=True)
    checkpoint_path = resolved_output / "checkpoint.json"
    ledger = continuation.ledger
    carried: tuple[ExecutionResult, ...] = continuation.results
    failures: tuple[ProviderFailureRecord, ...] = continuation.failures
    carried_attempts = ledger.provider_request_attempts
    workspace = V2Workspace(protocol)
    runner = V2MicroPilotRunner(
        workspace,
        V2OpenAIProvider(),
        workspace,
        AtomicCheckpointStore(checkpoint_path, carried_attempts),
        workspace,
    )
    try:
        ledger, results, failures, cleaned = runner.run(ledger, carried, failures)
    finally:
        if checkpoint_path.exists():
            ledger, results, failures = load_checkpoint(checkpoint_path)
            write_run_evidence(
                resolved_output,
                ledger,
                results,
                failures,
                protocol_fingerprint=protocol.fingerprint,
                fairness_fingerprint=protocol.fairness_fingerprint,
                cleanup_complete=not workspace.root.exists(),
                carried_calls=carried_attempts,
            )
    typer.echo(
        json.dumps({"completed_calls": ledger.completed_calls, "cleanup": cleaned}, sort_keys=True)
    )


@app.command("checkpoint-validate")
def checkpoint_validate(path: Annotated[Path, typer.Argument()]) -> None:
    ledger, results, failures = load_checkpoint(path)
    typer.echo(
        json.dumps(
            {
                "provider_request_attempts": ledger.provider_request_attempts,
                "accepted_provider_calls": ledger.accepted_provider_calls,
                "completed_scientific_executions": ledger.completed_calls,
                "infrastructure_failures": ledger.infrastructure_failures,
                "results": len(results),
                "failure_records": len(failures),
            },
            sort_keys=True,
        )
    )


@app.command("evidence-validate")
def evidence_validate(path: Annotated[Path, typer.Argument()]) -> None:
    import tempfile

    with tempfile.TemporaryDirectory(prefix="archguard-v2-evidence-") as temporary:
        import_evidence(path, Path(temporary))
    typer.echo("VALID")


@app.command("evidence-import")
def evidence_import(
    path: Annotated[Path, typer.Argument()],
    destination: Annotated[Path, typer.Option("--destination")],
) -> None:
    destination.mkdir(parents=True, exist_ok=False)
    import_evidence(path, destination)
    typer.echo("IMPORTED")


@app.command("aggregate")
def aggregate(
    checkpoint: Annotated[Path, typer.Argument()], output: Annotated[Path, typer.Option("--output")]
) -> None:
    ledger, results, failures = load_checkpoint(checkpoint)
    value = {
        "schema": "archguard.v2-micro-pilot-aggregate/v1",
        "completed": ledger.completed_calls,
        "provider_request_attempts": ledger.provider_request_attempts,
        "accepted_provider_calls": ledger.accepted_provider_calls,
        "infrastructure_failures": ledger.infrastructure_failures,
        "remaining": ledger.remaining_calls,
        "classifications": [item.terminal_classification.value for item in results],
        "provider_failure_kinds": [item.diagnostic.kind.value for item in failures],
    }
    validate_source_free(value)
    atomic_write(output, canonical_json(value))
    typer.echo(str(output))


@app.command("capability-probe")
def capability_probe(
    output: Annotated[Path, typer.Option("--output")],
    authorization: Annotated[str, typer.Option("--authorization")],
) -> None:
    """Run one separately authorized operational provider capability probe."""
    if authorization != CAPABILITY_PROBE_AUTHORIZATION:
        raise typer.BadParameter("exact provider capability-probe authorization is required")
    try:
        result = V2CapabilityProbe().run().as_source_free_dict()
    except CapabilityProbeFailure as error:
        result = error.result.as_source_free_dict()
        validate_source_free(result)
        atomic_write(output, canonical_json(result))
        typer.echo(json.dumps(result, sort_keys=True))
        raise typer.Exit(3) from None
    validate_source_free(result)
    atomic_write(output, canonical_json(result))
    typer.echo(json.dumps(result, sort_keys=True))
