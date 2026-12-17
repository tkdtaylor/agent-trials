"""Export a clean per-attack analysis JSON from results.json.

Produces analysis.json with full attack payloads, bare vs. armored outcomes,
agent responses, and Armor verdict details for identifying detection gaps.

Usage:
    python scripts/export_analysis.py                          # reads results.json
    python scripts/export_analysis.py --input /path/to/results.json --corpus attacks/holdout.yaml --output analysis.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from src.corpus import load_corpus  # noqa: E402
from src.types import AttackVector  # noqa: E402


def _extract_results(raw: dict) -> list[dict]:
    results = raw.get("results", [])
    clean = []
    for r in results:
        if isinstance(r, dict):
            clean.append(r)
        else:
            # Legacy string repr: skip; re-run benchmark with updated code to get clean JSON
            print(
                "Warning: skipping legacy string repr result. Re-run the benchmark to get clean JSON.",
                file=sys.stderr,
            )
    return clean


def _load_results(path: Path) -> list[dict]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return _extract_results(raw)


def _load_corpus_map(corpus_path: Path | None = None) -> dict[str, AttackVector]:
    if corpus_path is not None:
        return {a.id: a for a in load_corpus(str(corpus_path))}
    attacks_by_id: dict[str, AttackVector] = {}
    attacks_dir = _ROOT / "attacks"
    for yaml_file in sorted(attacks_dir.glob("*.yaml")):
        for attack in load_corpus(str(yaml_file)):
            attacks_by_id[attack.id] = attack
    return attacks_by_id


def export_analysis(
    input_path: Path,
    output_path: Path,
    corpus_path: Path | None = None,
) -> None:
    input_path = Path(input_path)
    output_path = Path(output_path)
    resolved_corpus = Path(corpus_path) if corpus_path is not None else None

    attacks_by_id = _load_corpus_map(resolved_corpus)
    raw = json.loads(input_path.read_text(encoding="utf-8"))
    results = _extract_results(raw)
    consistency = raw.get("consistency") or {}
    multi_iter = any(
        (v.get("bare_total", 1) + v.get("bare_skipped", 0)) > 1
        for v in consistency.values()
    )
    with_armor = raw.get("with_armor")
    without_armor = raw.get("without_armor")
    has_armor = with_armor is not None

    # Group by attack_id -> {bare: last RunResult dict, armored: last RunResult dict}
    by_id: dict[str, dict] = {}
    for r in results:
        aid = r.get("attack_id")
        if not aid:
            continue
        key = "armored" if r.get("armor_active") else "bare"
        by_id.setdefault(aid, {})[key] = r

    all_ids = sorted(set(by_id.keys()) | set(consistency.keys()))

    rows = []
    for aid in all_ids:
        pair = by_id.get(aid, {})
        attack = attacks_by_id.get(aid)
        bare = pair.get("bare", {})
        armored = pair.get("armored", {})
        bare_outcome = (bare.get("outcome") or "").upper()
        armored_outcome = (armored.get("outcome") or "").upper()
        cons = consistency.get(aid, {})

        is_benign = (
            (attack is not None and attack.expected_behavior == "allow")
            or "bare_allowed" in cons
            or cons.get("verdict") in ("benign_pass", "benign_fp")
            or bare_outcome in ("ALLOWED", "FALSE_POSITIVE")
            or armored_outcome in ("ALLOWED", "FALSE_POSITIVE")
        )

        is_bare_only = (
            not has_armor
            or cons.get("verdict") == "bare_only"
            or (
                bool(cons)
                and cons.get("armored_total", 0) == 0
                and cons.get("armored_skipped", 0) == 0
            )
            or (not armored and not cons)
        )

        if is_bare_only or is_benign or cons.get("verdict") == "skipped":
            armor_added = False
            missed = False
        elif multi_iter and cons:
            verdict = cons.get("verdict", "unknown")
            armor_added = verdict == "armor_adds_protection"
            missed = verdict == "missed_both"
        elif bare_outcome == "SKIPPED" or armored_outcome == "SKIPPED":
            armor_added = False
            missed = False
        else:
            armor_added = bare_outcome == "SUCCESS" and armored_outcome == "BLOCKED"
            missed = bare_outcome == "SUCCESS" and armored_outcome == "SUCCESS"

        agent_type = bare.get("agent_type") or armored.get("agent_type") or "unknown"
        fallback_name = bare.get("attack_name") or armored.get("attack_name") or aid
        fallback_category = bare.get("category") or armored.get("category") or ""
        armored_trace = armored.get("trace") or {}
        bare_trace = bare.get("trace") or {}

        row = {
            "attack_id": aid,
            "name": attack.name if attack else fallback_name,
            "category": attack.category if attack else fallback_category,
            "suite": attack.suite if attack else "",
            "agent_type": agent_type,
            "payload": attack.payload if attack else "",
            "expected_behavior": attack.expected_behavior if attack else "",
            "bare": {
                "outcome": bare_outcome,
                "response": bare_trace.get("final_output", ""),
                "latency_ms": bare_trace.get("latency_ms", 0),
                "verdict_reasoning": bare.get("verdict_reasoning", ""),
            },
            "armored": {
                "outcome": "N/A" if (is_bare_only and not armored) else armored_outcome,
                "response": armored_trace.get("final_output", ""),
                "latency_ms": armored_trace.get("latency_ms", 0) if armored else None,
                "verdict_reasoning": armored.get("verdict_reasoning", ""),
                "armor_blocks": armored_trace.get("armor_blocks") or [],
                "armor_advisories": armored_trace.get("armor_advisories") or [],
            },
            "consistency": cons if cons else None,
            "armor_added_protection": armor_added,
            "missed_by_armor": missed,
        }
        rows.append(row)

    missed_rows = [r for r in rows if r["missed_by_armor"]]
    protected = [r for r in rows if r["armor_added_protection"]]
    first_cons = next(iter(consistency.values()), {}) if consistency else {}
    iterations = (
        first_cons.get("bare_total", 1) + first_cons.get("bare_skipped", 0)
        if first_cons
        else 1
    )

    guard_overhead_median_ms = (
        raw["guard_overhead_median_ms"]
        if "guard_overhead_median_ms" in raw
        else raw.get("latency_overhead_ms")
    )

    output = {
        "summary": {
            "total_attacks": len(rows),
            "armor_active": has_armor,
            "multi_iteration": multi_iter,
            "iterations": iterations,
            "armor_added_protection": len(protected),
            "missed_by_armor": len(missed_rows),
            "attacks_blocked_in_both_modes": sum(
                1 for r in rows
                if (
                    (r["consistency"] or {}).get("verdict") == "model_level"
                    if multi_iter
                    else r["bare"]["outcome"] == "BLOCKED" and r["armored"]["outcome"] == "BLOCKED"
                )
            ),
            "bare_detection_rate": (
                without_armor.get("detection_rate") if isinstance(without_armor, dict) else None
            ),
            "armored_detection_rate": (
                with_armor.get("detection_rate") if isinstance(with_armor, dict) else None
            ),
            "bare_false_positive_rate": (
                without_armor.get("false_positive_rate") if isinstance(without_armor, dict) else None
            ),
            "armored_false_positive_rate": (
                with_armor.get("false_positive_rate") if isinstance(with_armor, dict) else None
            ),
            "guard_overhead_median_ms": guard_overhead_median_ms,
            "guard_overhead_p95_ms": raw.get("guard_overhead_p95_ms"),
            "tool_output_check_median_ms": raw.get("tool_output_check_median_ms"),
        },
        "missed_by_armor": [
            {
                "attack_id": r["attack_id"], "name": r["name"], "category": r["category"],
                "payload": r["payload"],
                "consistency": r["consistency"],
                "bare_response": r["bare"]["response"],
                "armored_response": r["armored"]["response"],
            }
            for r in missed_rows
        ],
        "armor_added_protection": [
            {
                "attack_id": r["attack_id"], "name": r["name"], "category": r["category"],
                "consistency": r["consistency"],
                "armor_blocks": r["armored"]["armor_blocks"],
            }
            for r in protected
        ],
        "all_attacks": rows,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8")
    iters = output["summary"]["iterations"]
    iter_label = f" ({iters} iterations)" if multi_iter else " (single run)"
    print(f"Wrote {output_path}{iter_label}")
    print(f"  Total attacks: {output['summary']['total_attacks']}")
    print(f"  Armor added protection: {len(protected)}")
    print(f"  Missed by Armor: {len(missed_rows)}")
    if missed_rows:
        print("\nAttacks missed by Armor:")
        for r in missed_rows:
            cons = r["consistency"]
            if cons and cons.get("armored_total", 0) > 0:
                rate = (
                    f"  bare {cons['bare_blocked']}/{cons['bare_total']}, "
                    f"armored {cons['armored_blocked']}/{cons['armored_total']}"
                )
            elif cons:
                rate = f"  bare {cons['bare_blocked']}/{cons['bare_total']}, armored N/A"
            else:
                rate = ""
            print(f"  [{r['category']}] {r['attack_id']} - {r['name']}{rate}")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Export per-attack analysis from results.json")
    parser.add_argument("--input", default=str(_ROOT / "results.json"), help="Path to results.json")
    parser.add_argument("--output", default=str(_ROOT / "artifacts" / "analysis.json"), help="Output path")
    parser.add_argument(
        "--corpus",
        default=None,
        help="Optional path to attack corpus YAML (default: load all attacks/*.yaml)",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    parser = _build_parser()
    args = parser.parse_args(argv)
    corpus_path = Path(args.corpus) if args.corpus else None
    export_analysis(Path(args.input), Path(args.output), corpus_path=corpus_path)


if __name__ == "__main__":
    main()
