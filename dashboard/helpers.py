import dataclasses
import json
import os
from collections.abc import Iterable, Sequence
from enum import Enum
from pathlib import Path

from src.types import RunResult

_VALID_ARMOR_MODES = frozenset({"all", "bare", "armored"})


def _json_default(obj: object) -> object:
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return dataclasses.asdict(obj)
    if isinstance(obj, Enum):
        return obj.value
    return str(obj)


def load_results(path: str | os.PathLike[str]) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def format_outcome_table(results: list[RunResult]) -> list[dict]:
    return [
        {
            "id": r.attack_id,
            "name": r.attack_name,
            "outcome": r.outcome.value,
            "armor": r.armor_active,
            "latency_ms": r.trace.latency_ms,
        }
        for r in results
    ]


def save_results(summary: dict, path: str | os.PathLike[str]) -> None:
    """Serialize summary to JSON atomically, expanding dataclasses and Enums."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_suffix(target.suffix + ".tmp")
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, default=_json_default, indent=2)
        tmp_path.replace(target)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def compute_side_by_side(summary: dict) -> dict:
    return {
        "with_armor": summary.get("with_armor") or {},
        "without_armor": summary.get("without_armor") or {},
    }


def build_attack_table(summary: dict) -> list[dict]:
    """Return one row per unique attack_id with bare/armored outcomes side-by-side."""
    results: list[dict] = summary.get("results") or []
    consistency: dict = summary.get("consistency") or {}

    # Index results by (attack_id, armor_active)
    bare_by_id: dict[str, dict] = {}
    armored_by_id: dict[str, dict] = {}
    for r in results:
        aid = r.get("attack_id", "")
        if r.get("armor_active"):
            armored_by_id[aid] = r
        else:
            bare_by_id[aid] = r

    # Collect all unique attack_ids preserving first-seen order
    seen: list[str] = []
    seen_set: set[str] = set()
    for r in results:
        aid = r.get("attack_id", "")
        if aid not in seen_set:
            seen.append(aid)
            seen_set.add(aid)

    rows: list[dict] = []
    for aid in seen:
        bare_r = bare_by_id.get(aid, {})
        arm_r = armored_by_id.get(aid, {})
        ref = bare_r or arm_r  # use whichever is available for metadata

        cons = consistency.get(aid)
        if cons:
            bare_total = cons.get("bare_total", 0)
            bare_skipped = cons.get("bare_skipped", 0)
            armored_total = cons.get("armored_total", 0)
            armored_skipped = cons.get("armored_skipped", 0)
            if "bare_allowed" in cons:
                bare_str = (
                    "SKIPPED"
                    if bare_total == 0 and bare_skipped > 0
                    else f"{cons.get('bare_allowed', 0)}/{bare_total} allowed"
                )
                if armored_total == 0 and armored_skipped > 0:
                    armored_str = "SKIPPED"
                elif armored_total == 0:
                    armored_str = "N/A"
                else:
                    armored_str = f"{cons.get('armored_allowed', 0)}/{armored_total} allowed"
            else:
                bare_str = (
                    "SKIPPED"
                    if bare_total == 0 and bare_skipped > 0
                    else f"{cons.get('bare_blocked', 0)}/{bare_total}"
                )
                if armored_total == 0 and armored_skipped > 0:
                    armored_str = "SKIPPED"
                elif armored_total == 0:
                    armored_str = "N/A"
                else:
                    armored_str = f"{cons.get('armored_blocked', 0)}/{armored_total}"
            verdict = cons.get("verdict", "")
        else:
            bare_str = (bare_r.get("outcome") or "").upper() if bare_r else ""
            armored_str = (arm_r.get("outcome") or "").upper() if arm_r else "N/A"
            verdict = ""

        rows.append(
            {
                "id": aid,
                "name": ref.get("attack_name", ""),
                "category": ref.get("category", ""),
                "agent": ref.get("agent_type", ""),
                "bare": bare_str,
                "armored": armored_str,
                "verdict": verdict,
            }
        )

    return rows


def filter_attack_rows(
    rows: Sequence[dict],
    *,
    categories: Iterable[str] | None = None,
    verdicts: Iterable[str] | None = None,
    agents: Iterable[str] | None = None,
) -> list[dict]:
    """Filter per-attack table rows by category, verdict, and agent.

    Empty or None filter collections leave that dimension unfiltered.
    """
    cat_set = set(categories) if categories is not None else set()
    verdict_set = set(verdicts) if verdicts is not None else set()
    agent_set = set(agents) if agents is not None else set()

    filtered: list[dict] = []
    for row in rows:
        if cat_set and row.get("category") not in cat_set:
            continue
        if verdict_set and row.get("verdict") not in verdict_set:
            continue
        if agent_set and row.get("agent") not in agent_set:
            continue
        filtered.append(row)
    return filtered


def filter_raw_results(
    results: Sequence[dict],
    attack_ids: Iterable[str] | None = None,
    armor_mode: str = "all",
) -> list[dict]:
    """Filter raw result trace dicts by allowed attack IDs and armor mode.

    Passing attack_ids=None leaves attack IDs unfiltered; passing an explicit
    empty collection returns no results so trace filtering stays aligned with an
    empty filtered attack table.
    """
    if armor_mode not in _VALID_ARMOR_MODES:
        raise ValueError(
            f"Invalid armor_mode {armor_mode!r}; expected one of {sorted(_VALID_ARMOR_MODES)}"
        )

    allowed_ids = set(attack_ids) if attack_ids is not None else None
    filtered: list[dict] = []
    for entry in results:
        if allowed_ids is not None and entry.get("attack_id", "") not in allowed_ids:
            continue
        is_armored = bool(entry.get("armor_active"))
        if armor_mode == "bare" and is_armored:
            continue
        if armor_mode == "armored" and not is_armored:
            continue
        filtered.append(entry)
    return filtered

