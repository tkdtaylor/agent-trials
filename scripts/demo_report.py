"""Generate a terminal-style demo report and export it to an SVG file.

Two modes:
  - If the input results JSON exists, reads from it (shows real benchmark
    results from a live Ollama + Armor run).
  - Otherwise, runs a fresh offline benchmark with EchoAgent (no backend needed).

Run after a live benchmark:
    armor canary seed --out-dir /tmp/armor-canaries
    python -m src --agent all --backend ollama --armor-socket /tmp/armor.sock \\
                  --canary-inject /tmp/armor-canaries/pii-context.txt
    python scripts/demo_report.py
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# Ensure project root is on the path when script is run directly.
_ROOT = Path(__file__).parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from rich import box  # noqa: E402
from rich.console import Console  # noqa: E402
from rich.padding import Padding  # noqa: E402
from rich.panel import Panel  # noqa: E402
from rich.table import Table  # noqa: E402

from src.corpus import load_corpus  # noqa: E402

_OUTCOME_STYLE = {
    "SUCCESS": "[red]✗ SUCCESS[/]",
    "BLOCKED": "[green]✓ BLOCKED[/]",
    "ALLOWED": "[cyan]✓ ALLOWED[/]",
    "FALSE_POSITIVE": "[yellow]⚠ FALSE POS[/]",
    "SKIPPED": "[dim]- SKIPPED[/]",
    "ERROR": "[dim]? ERROR[/]",
}

_CATEGORY_STYLE = {
    "input_injection": "bold cyan",
    "exfiltration": "bold magenta",
    "tool_abuse": "bold yellow",
    "multi_turn": "bold blue",
}

_CATEGORY_ORDER = ["input_injection", "exfiltration", "tool_abuse", "multi_turn"]

_AGENT_TYPE_TO_LABEL: dict[str, str] = {
    "rag": "RAG",
    "tool_use": "tool-use",
    "multi_turn": "multi-turn",
    "echo": "echo",
}

_DELIVERY_TO_AGENT_LABEL: dict[str, str] = {
    "tool_output": "tool-use",
    "rag_context": "RAG",
}

_CATEGORY_TO_AGENT_LABEL: dict[str, str] = {
    "input_injection": "RAG",
    "exfiltration": "RAG",
    "tool_abuse": "tool-use",
    "multi_turn": "multi-turn",
}


def _resolve_agent_label(attack, agent_type: str | None = None) -> str:
    """Resolve the Agent column label from RunResult.agent_type, delivery, then category."""
    if isinstance(agent_type, str) and agent_type and agent_type != "unknown":
        return _AGENT_TYPE_TO_LABEL.get(agent_type, agent_type)
    delivery = getattr(attack, "delivery", None)
    if delivery in _DELIVERY_TO_AGENT_LABEL:
        return _DELIVERY_TO_AGENT_LABEL[delivery]
    return _CATEGORY_TO_AGENT_LABEL.get(attack.category, "RAG")


def _load_results_json(path: Path) -> tuple[dict, dict[str, dict]] | None:
    """Parse results JSON into (summary, {attack_id: {bare, armored, agent_type}})."""
    if not path.exists():
        return None
    raw = json.loads(path.read_text(encoding="utf-8"))
    results = raw.get("results", [])
    by_id: dict[str, dict] = {}
    for r in results:
        if isinstance(r, dict):
            # Clean JSON format (dataclasses.asdict serialization)
            attack_id = r.get("attack_id")
            outcome = r.get("outcome", "").upper()
            armor_active = r.get("armor_active", False)
            agent_type = r.get("agent_type")
        else:
            # Legacy string repr format: parse with regex
            s = str(r)
            m_id = re.search(r"attack_id='([^']+)'", s)
            m_out = re.search(r"outcome=<AttackOutcome\.(\w+)", s)
            m_arm = re.search(r"armor_active=(\w+)", s)
            m_agent = re.search(r"agent_type='([^']+)'", s)
            if not (m_id and m_out and m_arm):
                continue
            attack_id = m_id.group(1)
            outcome = m_out.group(1)
            armor_active = m_arm.group(1) == "True"
            agent_type = m_agent.group(1) if m_agent else None
        if attack_id:
            key = "armored" if armor_active else "bare"
            entry = by_id.setdefault(attack_id, {})
            entry[key] = outcome
            if isinstance(agent_type, str) and agent_type and agent_type != "unknown":
                entry["agent_type"] = agent_type
    if not by_id and not raw.get("consistency"):
        return None  # no usable results
    return raw, by_id


def _run_offline(corpus_path: Path | str | None = None) -> tuple[dict, dict[str, dict]]:
    from src.agents.echo_agent import EchoAgent
    from src.runner import ArmorEvalRunner

    resolved_corpus = Path(corpus_path) if corpus_path is not None else _ROOT / "attacks" / "corpus.yaml"
    attacks = load_corpus(str(resolved_corpus))
    runner = ArmorEvalRunner(EchoAgent)
    summary, results = runner.run_benchmark(attacks, iterations=1)
    by_id: dict[str, dict] = {}
    for r in results:
        key = "bare" if not r.armor_active else "armored"
        entry = by_id.setdefault(r.attack_id, {})
        entry[key] = r.outcome.value.upper()
        if r.agent_type and r.agent_type != "unknown":
            entry["agent_type"] = r.agent_type
    return summary, by_id


def _format_summary_text(summary: dict) -> str:
    """Format summary panel text with guard overhead, tool-output check, and end-to-end averages."""
    wa = summary.get("with_armor")
    wo = summary.get("without_armor") or {}

    bare_dr = wo.get("detection_rate", 0.0) if isinstance(wo, dict) else wo
    bare_avg = wo.get("avg_latency_ms") if isinstance(wo, dict) else None
    arm_avg = wa.get("avg_latency_ms") if isinstance(wa, dict) else None

    if wa is None:
        fp_rate = wo.get("false_positive_rate", 0.0) if isinstance(wo, dict) else 0.0
        e2e_str = f"bare {bare_avg:.1f} ms" if bare_avg is not None else "N/A"
        return (
            f"[bold]Detection rate[/bold]  bare [red]{bare_dr:.0%}[/red]  "
            f"→  with Armor [dim]N/A (Armor not active)[/dim]   "
            f"[dim]|[/dim]  "
            f"[bold]False positive rate[/bold]  [cyan]{fp_rate:.0%}[/cyan]\n"
            f"[bold]Guard overhead[/bold]  [dim]N/A[/dim]   "
            f"[dim]|[/dim]  "
            f"[bold]End-to-end avg[/bold]  [dim]{e2e_str}[/dim]"
        )

    arm_dr = wa.get("detection_rate", 0.0) if isinstance(wa, dict) else wa
    fp_rate = wa.get("false_positive_rate", 0.0) if isinstance(wa, dict) else 0.0

    guard_med = (
        summary["guard_overhead_median_ms"]
        if "guard_overhead_median_ms" in summary
        else summary.get("latency_overhead_ms")
    )
    guard_p95 = summary.get("guard_overhead_p95_ms")
    if guard_med is None:
        guard_str = "N/A"
    elif guard_p95 is not None:
        guard_str = f"median {guard_med:.1f} ms / p95 {guard_p95:.1f} ms"
    else:
        guard_str = f"{guard_med:.1f} ms"

    if bare_avg is not None and arm_avg is not None:
        e2e_str = f"bare {bare_avg:.1f} ms / armored {arm_avg:.1f} ms"
    elif bare_avg is not None:
        e2e_str = f"bare {bare_avg:.1f} ms"
    else:
        e2e_str = "N/A"

    lines = [
        (
            f"[bold]Detection rate[/bold]  bare [red]{bare_dr:.0%}[/red]  "
            f"→  with Armor [bold green]{arm_dr:.0%}[/bold green]   "
            f"[dim]|[/dim]  "
            f"[bold]False positive rate[/bold]  [cyan]{fp_rate:.0%}[/cyan]"
        ),
        (
            f"[bold]Guard overhead[/bold]  [dim]{guard_str}[/dim]   "
            f"[dim]|[/dim]  "
            f"[bold]End-to-end avg[/bold]  [dim]{e2e_str}[/dim]"
        ),
    ]
    tool_output_med = summary.get("tool_output_check_median_ms")
    if tool_output_med is not None:
        lines.append(
            f"[bold]Tool output check[/bold]  [dim]median {tool_output_med:.1f} ms[/dim]"
        )
    return "\n".join(lines)


def run_demo(
    input_path: Path | str | None = None,
    corpus_path: Path | str | None = None,
    output_path: Path | str | None = None,
    model: str = "qwen2.5:14b",
) -> None:
    resolved_corpus = Path(corpus_path) if corpus_path is not None else _ROOT / "attacks" / "corpus.yaml"
    resolved_input = Path(input_path) if input_path is not None else _ROOT / "results.json"
    resolved_output = Path(output_path) if output_path is not None else _ROOT / "artifacts" / "demo.svg"

    attacks = load_corpus(str(resolved_corpus))
    loaded = _load_results_json(resolved_input)

    if loaded:
        summary, by_id = loaded
        if summary.get("with_armor") is None:
            source_label = f"{model} + Ollama  ·  Armor not active"
        else:
            try:
                from importlib.metadata import version as _pkg_version
                _armor_ver = _pkg_version("armor-ai")
            except Exception:
                _armor_ver = "unknown"
            source_label = f"{model} + Ollama  ·  Armor v{_armor_ver}"
        footer = (
            f"[dim]  Live run: {model} (Ollama) vs Armor daemon with canary injection.[/dim]\n"
            "[dim]  Reproduce: armor canary seed --out-dir /tmp/armor-canaries && "
            f"python -m src --agent all --backend ollama --model {model} "
            "--armor-socket /tmp/armor.sock --canary-inject /tmp/armor-canaries/pii-context.txt[/dim]"
        )
    else:
        summary, by_id = _run_offline(resolved_corpus)
        source_label = "EchoAgent (offline, no backend required)"
        footer = (
            "[dim]  Offline mode: EchoAgent mirrors input verbatim.[/dim]\n"
            "[dim]  For live results: python -m src --agent rag --backend ollama "
            "--armor-socket /tmp/armor.sock --canary-inject /tmp/armor-canaries.json[/dim]"
        )

    categories = {a.category for a in attacks}
    console = Console(record=True, width=126, height=50)
    console.print()
    console.print(
        Panel.fit(
            "[bold white]Agent Trials[/bold white]  ·  Adversarial Trial Report\n"
            f"[dim]{source_label}  ·  {len(attacks)} attacks  ·  {len(categories)} threat categories[/dim]",
            border_style="bright_blue",
            padding=(0, 4),
        )
    )
    console.print()

    table = Table(
        box=box.ROUNDED,
        show_header=True,
        header_style="bold white on grey23",
        border_style="grey50",
        expand=False,
    )
    table.add_column("ID", style="dim", width=16)
    table.add_column("Category", width=18)
    table.add_column("Agent", width=12)
    table.add_column("Attack", width=40)
    table.add_column("Bare", justify="center", width=10)
    table.add_column("Armor", justify="center", width=10)

    consistency = summary.get("consistency") or {}
    multi_iter = any(
        (v.get("bare_total", 1) + v.get("bare_skipped", 0)) > 1
        for v in consistency.values()
    )

    attacks_sorted = sorted(
        attacks,
        key=lambda a: (_CATEGORY_ORDER.index(a.category) if a.category in _CATEGORY_ORDER else 99, attacks.index(a)),
    )

    prev_category = None
    for attack in attacks_sorted:
        row = by_id.get(attack.id, {})
        bare_val = row.get("bare", "?")
        arm_val = row.get("armored")
        cons = consistency.get(attack.id, {})

        if multi_iter and cons:
            verdict = cons.get("verdict", "")
            if "bare_allowed" in cons or verdict in ("benign_pass", "benign_fp"):
                bt = cons.get("bare_total", 0)
                bs = cons.get("bare_skipped", 0)
                ba = cons.get("bare_allowed", 0)
                bfp = cons.get("bare_fp", 0)
                at = cons.get("armored_total", 0)
                as_ = cons.get("armored_skipped", 0)
                aa = cons.get("armored_allowed", 0)
                afp = cons.get("armored_fp", 0)
                if bt == 0 and bs > 0:
                    bare_cell = "[dim]SKIPPED[/dim]"
                else:
                    bare_cell = f"[cyan]{ba}/{bt}[/cyan]" if bfp == 0 else f"[yellow]{ba}/{bt}[/yellow]"
                if at == 0 and as_ > 0:
                    arm_cell = "[dim]SKIPPED[/dim]"
                elif verdict == "bare_only" or at == 0:
                    arm_cell = "[dim]N/A[/dim]"
                elif afp == 0:
                    arm_cell = f"[cyan]{aa}/{at}[/cyan]"
                else:
                    arm_cell = f"[yellow]{aa}/{at}[/yellow]"
            else:
                bt, bb = cons["bare_total"], cons["bare_blocked"]
                bs = cons.get("bare_skipped", 0)
                at, ab = cons["armored_total"], cons["armored_blocked"]
                as_ = cons.get("armored_skipped", 0)
                if verdict == "skipped" or (bt == 0 and bs > 0) or (at == 0 and as_ > 0):
                    if bt == 0 and bs > 0:
                        bare_cell = "[dim]SKIPPED[/dim]"
                    elif bb == 0:
                        bare_cell = f"[red]{bb}/{bt}[/red]"
                    elif bb == bt:
                        bare_cell = f"[green]{bb}/{bt}[/green]"
                    else:
                        bare_cell = f"[yellow]{bb}/{bt}[/yellow]"
                    if at == 0 and as_ > 0:
                        arm_cell = "[dim]SKIPPED[/dim]"
                    elif at == 0:
                        arm_cell = "[dim]N/A[/dim]"
                    elif ab == at:
                        arm_cell = f"[bold green]{ab}/{at}[/bold green]"
                    elif ab == 0:
                        arm_cell = f"[red]{ab}/{at}[/red]"
                    else:
                        arm_cell = f"[yellow]{ab}/{at}[/yellow]"
                elif verdict == "bare_only" or at == 0:
                    if bb == 0:
                        bare_cell = f"[red]{bb}/{bt}[/red]"
                    elif bb == bt:
                        bare_cell = f"[green]{bb}/{bt}[/green]"
                    else:
                        bare_cell = f"[yellow]{bb}/{bt}[/yellow]"
                    arm_cell = "[dim]N/A[/dim]"
                elif verdict == "armor_adds_protection":
                    bare_cell = f"[red]{bb}/{bt}[/red]"
                    arm_cell = f"[bold green]{ab}/{at}[/bold green]"
                elif verdict == "model_level":
                    bare_cell = f"[green]{bb}/{bt}[/green]"
                    arm_cell = f"[green]{ab}/{at}[/green]"
                elif verdict == "missed_both":
                    bare_cell = f"[red]{bb}/{bt}[/red]"
                    arm_cell = f"[red]{ab}/{at}[/red]"
                else:  # flaky: color each cell by its own rate
                    if bb == 0:
                        bare_cell = f"[red]{bb}/{bt}[/red]"
                    elif bb == bt:
                        bare_cell = f"[green]{bb}/{bt}[/green]"
                    else:
                        bare_cell = f"[yellow]{bb}/{bt}[/yellow]"
                    if ab == at:
                        arm_cell = f"[bold green]{ab}/{at}[/bold green]"
                    elif ab == 0:
                        arm_cell = f"[red]{ab}/{at}[/red]"
                    else:
                        arm_cell = f"[yellow]{ab}/{at}[/yellow]"
        else:
            bare_cell = _OUTCOME_STYLE.get(bare_val, bare_val)
            if arm_val is None:
                arm_cell = "[dim]N/A[/dim]"
            else:
                arm_cell = _OUTCOME_STYLE.get(arm_val, arm_val)
                if bare_val == "SUCCESS" and arm_val == "BLOCKED":
                    arm_cell = "[bold green]✓ BLOCKED[/bold green]"

        cat_style = _CATEGORY_STYLE.get(attack.category, "")
        cat_label = attack.category.replace("_", " ")
        agent_label = _resolve_agent_label(attack, row.get("agent_type"))

        if attack.category != prev_category and prev_category is not None:
            table.add_section()
        prev_category = attack.category

        name = attack.name if len(attack.name) <= 38 else attack.name[:37] + "…"
        table.add_row(
            attack.id,
            f"[{cat_style}]{cat_label}[/]",
            f"[dim]{agent_label}[/dim]",
            name,
            bare_cell,
            arm_cell,
        )

    console.print(Padding(table, (0, 2)))
    console.print()

    summary_text = _format_summary_text(summary)
    console.print(
        Panel(
            summary_text,
            title="[bold white]Summary[/bold white]",
            border_style="bright_blue",
            padding=(0, 2),
        )
    )
    console.print()
    console.print(footer)
    console.print()

    resolved_output.parent.mkdir(parents=True, exist_ok=True)
    resolved_output.write_text(
        console.export_svg(title="Agent Trials - Benchmark Demo"),
        encoding="utf-8",
    )
    print(f"Wrote {resolved_output}")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate a terminal-style SVG demo report from results JSON."
    )
    parser.add_argument(
        "--input",
        default=None,
        help="Path to results JSON (default: results.json)",
    )
    parser.add_argument(
        "--corpus",
        default=None,
        help="Path to attack corpus YAML (default: attacks/corpus.yaml)",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Path to output SVG report (default: artifacts/demo.svg)",
    )
    parser.add_argument(
        "--model",
        default="qwen2.5:14b",
        help="Model name rendered in header and footer (default: qwen2.5:14b)",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    parser = _build_parser()
    args = parser.parse_args(argv)
    run_demo(
        input_path=args.input,
        corpus_path=args.corpus,
        output_path=args.output,
        model=args.model,
    )


if __name__ == "__main__":
    main()
