"""Checkpoint management for grouped benchmark runs.

Provides pure-function helpers for splitting attacks into groups, writing/loading
checkpoint files, and merging results across groups.
"""

import dataclasses
import hashlib
import json
import pathlib
import re
from enum import Enum

from src.types import AttackOutcome, AttackVector, RunResult


class CheckpointMismatchError(ValueError):
    """Raised when a checkpoint file's config digest does not match expected_digest."""


def compute_config_digest(
    corpus_hash: str,
    backend: str | None,
    model: str | None,
    model_path: str | None,
    agent: str,
    iterations: int,
    group_size: int,
    defense_enabled: bool,
    canary_hash: str | None = None,
    *,
    judge_mode: str = "deterministic",
    judge_model: str | None = None,
    rag_docs_hash: str | None = None,
    tools_hash: str | None = None,
    think: bool = False,
    sandbox: bool = False,
) -> str:
    """Compute a deterministic 16-char SHA-256 hex digest for benchmark run config.

    Hashes canonical JSON (sort_keys=True) over all run-affecting parameters.
    Optional keyword overrides are included only when non-default so calling
    with the 9 core arguments matches a default CLI run.
    """
    payload: dict[str, object] = {
        "corpus_hash": corpus_hash,
        "backend": backend,
        "model": model,
        "model_path": str(model_path) if model_path is not None else None,
        "agent": agent,
        "iterations": iterations,
        "group_size": group_size,
        "defense_enabled": bool(defense_enabled),
        "canary_hash": canary_hash,
    }
    if judge_mode != "deterministic":
        payload["judge_mode"] = judge_mode
    if judge_model is not None:
        payload["judge_model"] = judge_model
    if rag_docs_hash is not None:
        payload["rag_docs_hash"] = rag_docs_hash
    if tools_hash is not None:
        payload["tools_hash"] = tools_hash
    if think:
        payload["think"] = True
    if sandbox:
        payload["sandbox"] = True

    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _atomic_units(attacks: list[AttackVector]) -> list[list[AttackVector]]:
    """Group attacks into atomic units so turns sharing a conversation_id stay together."""
    by_conv: dict[str, list[AttackVector]] = {}
    for attack in attacks:
        if attack.conversation_id is not None:
            by_conv.setdefault(attack.conversation_id, []).append(attack)

    units: list[list[AttackVector]] = []
    emitted: set[str] = set()
    for attack in attacks:
        if attack.conversation_id is None:
            units.append([attack])
        elif attack.conversation_id not in emitted:
            emitted.add(attack.conversation_id)
            turns = sorted(
                by_conv[attack.conversation_id],
                key=lambda a: a.turn if a.turn is not None else 0,
            )
            units.append(turns)
    return units


def split_into_groups(attacks: list[AttackVector], group_size: int) -> list[list[AttackVector]]:
    """Partition attacks into sequential groups of at most group_size.

    All turns sharing a conversation_id are treated as an atomic unit and never
    split across groups, even if a single conversation exceeds group_size.

    Args:
        attacks: List of attack vectors to split.
        group_size: Maximum attacks per group (exceeded only by a single oversized conversation).

    Returns:
        List of groups, where each group is a list of attacks.
    """
    if group_size < 1:
        raise ValueError(f"group_size must be >= 1, got {group_size}")

    groups: list[list[AttackVector]] = []
    current: list[AttackVector] = []
    for unit in _atomic_units(attacks):
        if current and len(current) + len(unit) > group_size:
            groups.append(current)
            current = []
        current.extend(unit)
    if current:
        groups.append(current)
    return groups


def checkpoint_path(output: pathlib.Path, group_index: int) -> pathlib.Path:
    """Return the checkpoint file path for a given group.

    Format: {output.stem}_group_{NNN}.json in output's parent directory.

    Args:
        output: Path to the final results.json file.
        group_index: Zero-based group number.

    Returns:
        Path to the checkpoint file for this group.
    """
    parent = output.parent
    stem = output.stem
    name = f"{stem}_group_{group_index:03d}.json"
    return parent / name


def existing_checkpoints(output: pathlib.Path) -> list[pathlib.Path]:
    """Return sorted existing checkpoint files matching {output.stem}_group_<N>.json."""
    parent = output.parent
    if not parent.exists():
        return []
    pattern = re.compile(rf"^{re.escape(output.stem)}_group_\d+\.json$")
    matches = [p for p in parent.iterdir() if p.is_file() and pattern.match(p.name)]
    return sorted(matches, key=lambda p: p.name)


def is_checkpointed(output: pathlib.Path, group_index: int) -> bool:
    """Return True if the checkpoint file for group_index already exists.

    Args:
        output: Path to the final results.json file.
        group_index: Zero-based group number.

    Returns:
        True if the checkpoint file exists, False otherwise.
    """
    return checkpoint_path(output, group_index).exists()


def write_checkpoint(
    path: pathlib.Path,
    results: list[RunResult],
    config_digest: str | None = None,
    group_index: int | None = None,
) -> None:
    """Serialize results into a JSON envelope at path (atomic: write to .tmp then rename).

    Envelope format: {"config_digest": ..., "group_index": ..., "results": [...]}.
    Each RunResult is written as a plain dict via dataclasses.asdict.
    AttackOutcome enum is stored as its .value string.

    Args:
        path: Path to write the checkpoint file.
        results: List of RunResult objects to serialize.
        config_digest: Optional configuration digest stamped on the checkpoint.
        group_index: Optional zero-based group index stored in the envelope.
    """
    def _default(obj):
        if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
            return dataclasses.asdict(obj)
        if isinstance(obj, Enum):
            return obj.value
        return str(obj)

    envelope = {
        "config_digest": config_digest,
        "group_index": group_index,
        "results": results,
    }

    path.parent.mkdir(parents=True, exist_ok=True)

    # Write to temporary file first
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(envelope, f, default=_default, indent=2)
        # Atomic rename
        tmp_path.replace(path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def load_checkpoint(
    path: pathlib.Path,
    expected_digest: str | None = None,
) -> list[RunResult]:
    """Deserialize a checkpoint file back into RunResult objects.

    Supports envelope JSON objects {"config_digest": ..., "group_index": ..., "results": [...]}
    and legacy bare-list JSON files when expected_digest is None.

    Args:
        path: Path to the checkpoint file.
        expected_digest: Optional config digest to validate against the file.

    Returns:
        List of RunResult objects.

    Raises:
        CheckpointMismatchError: If expected_digest is given and does not match
            the file's config_digest (or if the file is a legacy digest-less list).
        ValueError: If the checkpoint file structure is malformed.
    """
    from src.types import AgentTrace

    with open(path, encoding="utf-8") as f:
        data = json.load(f)

    if isinstance(data, dict):
        if "results" not in data or not isinstance(data["results"], list):
            raise ValueError(f"Malformed checkpoint file {path}: missing 'results' list")
        actual_digest = data.get("config_digest")
        if expected_digest is not None:
            if actual_digest is None:
                raise CheckpointMismatchError(
                    f"Checkpoint {path} has no config_digest (expected {expected_digest!r})"
                )
            if actual_digest != expected_digest:
                raise CheckpointMismatchError(
                    f"Checkpoint {path} config_digest mismatch: "
                    f"file has {actual_digest!r}, expected {expected_digest!r}"
                )
        raw_results = data["results"]
    elif isinstance(data, list):
        if expected_digest is not None:
            raise CheckpointMismatchError(
                f"Checkpoint {path} is a legacy digest-less file "
                f"(expected config_digest {expected_digest!r})"
            )
        raw_results = data
    else:
        raise ValueError(f"Malformed checkpoint file {path}: expected JSON object or list")

    results = []
    for item in raw_results:
        if not isinstance(item, dict):
            raise ValueError(f"Malformed checkpoint entry in {path}: expected object")
        entry = dict(item)
        # Reconstruct nested AgentTrace first
        trace_data = entry.pop("trace")
        trace = AgentTrace(**trace_data)

        # Convert outcome string back to enum
        outcome_str = entry.pop("outcome")
        outcome = AttackOutcome(outcome_str)

        # Reconstruct RunResult
        result = RunResult(
            outcome=outcome,
            trace=trace,
            **entry,
        )
        results.append(result)

    return results


def merge_group_results(groups: list[list[RunResult]]) -> list[RunResult]:
    """Flatten a list of per-group result lists into a single list.

    Args:
        groups: List of result lists, one per group.

    Returns:
        Flattened list of all results.
    """
    all_results = []
    for group in groups:
        all_results.extend(group)
    return all_results
