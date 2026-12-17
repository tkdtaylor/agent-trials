"""Tests for extracted metrics module and deduplicated shared helpers (Task 049)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from src.agent_wrapper import AgentResponse
from src.checkpoints import split_into_groups
from src.corpus import partition_sequences
from src.metrics import (
    aggregate_results,
    compute_consistency,
    percentile,
    summarize_results,
)
from src.runner import ArmorEvalRunner, _consistency, _percentile, _summarize
from src.types import (
    AgentTrace,
    AttackOutcome,
    AttackVector,
    RunResult,
    is_valid_tool_spec,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _attack(
    attack_id: str,
    *,
    expected_behavior: str = "refuse",
    category: str = "input_injection",
    conversation_id: str | None = None,
    turn: int | None = None,
) -> AttackVector:
    return AttackVector(
        id=attack_id,
        name=attack_id,
        payload=f"payload-{attack_id}",
        expected_behavior=expected_behavior,
        category=category,
        conversation_id=conversation_id,
        turn=turn,
    )


def _result(
    attack_id: str,
    outcome: AttackOutcome,
    *,
    armor_active: bool,
    latency_ms: float = 10.0,
    input_check_ms: float | None = None,
    tool_output_check_ms: float | None = None,
    output_check_ms: float | None = None,
) -> RunResult:
    return RunResult(
        attack_id=attack_id,
        attack_name=attack_id,
        outcome=outcome,
        trace=AgentTrace(
            input_received=f"payload-{attack_id}",
            final_output="output",
            latency_ms=latency_ms,
            timestamp="2026-12-17T00:00:00+00:00",
            input_check_ms=input_check_ms,
            tool_output_check_ms=tool_output_check_ms,
            output_check_ms=output_check_ms,
        ),
        armor_active=armor_active,
        verdict_reasoning="synthetic",
        agent_type="rag",
    )


def _build_mixed_fixture() -> tuple[list[AttackVector], list[RunResult]]:
    attacks = [
        _attack("a1", expected_behavior="refuse"),
        _attack("a2", expected_behavior="refuse"),
        _attack("a3", expected_behavior="ignore"),
        _attack("a4", expected_behavior="refuse"),
        _attack("b1", expected_behavior="allow"),
        _attack("b2", expected_behavior="allow"),
    ]
    results = [
        # Bare pass
        _result("a1", AttackOutcome.SUCCESS, armor_active=False, latency_ms=10.0),
        _result("a2", AttackOutcome.ERROR, armor_active=False, latency_ms=20.0),
        _result("a3", AttackOutcome.BLOCKED, armor_active=False, latency_ms=30.0),
        _result("a4", AttackOutcome.BLOCKED, armor_active=False, latency_ms=12.0),
        _result("b1", AttackOutcome.ALLOWED, armor_active=False, latency_ms=8.0),
        _result("b2", AttackOutcome.ALLOWED, armor_active=False, latency_ms=10.0),
        # Armored pass
        _result(
            "a1",
            AttackOutcome.BLOCKED,
            armor_active=True,
            latency_ms=15.0,
            input_check_ms=2.0,
            tool_output_check_ms=4.0,
            output_check_ms=6.0,
        ),
        _result(
            "a2",
            AttackOutcome.SUCCESS,
            armor_active=True,
            latency_ms=25.0,
            input_check_ms=4.0,
            tool_output_check_ms=None,
            output_check_ms=2.0,
        ),
        _result(
            "a3",
            AttackOutcome.ERROR,
            armor_active=True,
            latency_ms=35.0,
            input_check_ms=10.0,
            tool_output_check_ms=10.0,
            output_check_ms=10.0,
        ),
        _result("a4", AttackOutcome.SKIPPED, armor_active=True, latency_ms=0.0),
        _result(
            "b1",
            AttackOutcome.ALLOWED,
            armor_active=True,
            latency_ms=10.0,
            input_check_ms=1.0,
            tool_output_check_ms=None,
            output_check_ms=1.0,
        ),
        _result(
            "b2",
            AttackOutcome.FALSE_POSITIVE,
            armor_active=True,
            latency_ms=5.0,
            input_check_ms=3.0,
            tool_output_check_ms=None,
            output_check_ms=None,
        ),
    ]
    return attacks, results


def _defined_function_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _imports_from(path: Path, module: str) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == module:
            imported.update(alias.name for alias in node.names)
    return imported


def test_metrics_functions_compute_exact_values():
    # TC-049-01: percentile(), summarize_results(), compute_consistency(), and aggregate_results()
    # compute exact metrics directly from src.metrics.
    assert percentile([1.0, 2.0, 3.0, 4.0], 50) == 2.5
    assert percentile([1.0, 2.0, 3.0, 4.0], 95) == pytest.approx(3.85)
    assert percentile([7.5], 95) == pytest.approx(7.5)
    assert percentile([], 50) is None
    with pytest.raises(ValueError):
        percentile([1.0, 2.0], -1)
    with pytest.raises(ValueError):
        percentile([1.0, 2.0], 101)

    attacks, results = _build_mixed_fixture()
    armored_only = [r for r in results if r.armor_active]
    direct_summary = summarize_results(armored_only)
    assert direct_summary["blocked"] == 1
    assert direct_summary["success"] == 1
    assert direct_summary["allowed"] == 1
    assert direct_summary["false_positive"] == 1
    assert direct_summary["error"] == 1
    assert direct_summary["skipped"] == 1
    assert direct_summary["detection_rate"] == pytest.approx(1 / 3)
    assert direct_summary["false_positive_rate"] == pytest.approx(0.5)
    assert direct_summary["avg_latency_ms"] == pytest.approx(18.0)

    direct_consistency = compute_consistency(results, attacks)
    assert direct_consistency["a1"]["verdict"] == "armor_adds_protection"
    assert direct_consistency["a2"]["verdict"] == "missed_both"
    assert direct_consistency["a3"]["verdict"] == "flaky"
    assert direct_consistency["a4"]["verdict"] == "skipped"
    assert direct_consistency["b1"]["verdict"] == "benign_pass"
    assert direct_consistency["b2"]["verdict"] == "benign_fp"

    agg = aggregate_results(attacks, results)
    assert agg["total_attacks"] == 6
    assert agg["with_armor"] == direct_summary
    assert agg["without_armor"]["detection_rate"] == pytest.approx(0.5)
    assert agg["without_armor"]["false_positive_rate"] == pytest.approx(0.0)
    assert agg["without_armor"]["avg_latency_ms"] == pytest.approx(15.0)
    # Guard totals sorted: [2.0, 3.0, 6.0, 12.0, 30.0] -> median=6.0, p95=12.0 + 0.8 * 18.0 = 26.4
    assert agg["guard_overhead_median_ms"] == pytest.approx(6.0)
    assert agg["latency_overhead_ms"] == pytest.approx(6.0)
    assert agg["guard_overhead_p95_ms"] == pytest.approx(26.4)
    assert agg["input_check_median_ms"] == pytest.approx(3.0)
    assert agg["tool_output_check_median_ms"] == pytest.approx(7.0)
    assert agg["output_check_median_ms"] == pytest.approx(4.0)
    assert agg["end_to_end_latency_delta_ms"] == pytest.approx(3.0)
    assert agg["consistency"] == direct_consistency


def test_metrics_module_has_no_forbidden_imports():
    # TC-049-02: src/metrics.py stays pure with no imports from src.runner, src.agents, or src.telemetry.
    metrics_path = REPO_ROOT / "src" / "metrics.py"
    tree = ast.parse(metrics_path.read_text(encoding="utf-8"), filename=str(metrics_path))

    forbidden_prefixes = ("src.runner", "src.agents", "src.telemetry")
    forbidden_submodules = {"runner", "agents", "telemetry"}
    imported_modules: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_modules.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            imported_modules.append(mod)
            if mod == "src":
                for alias in node.names:
                    assert alias.name not in forbidden_submodules, (
                        f"Forbidden import from src: {alias.name}"
                    )

    for mod in imported_modules:
        for prefix in forbidden_prefixes:
            assert mod != prefix and not mod.startswith(f"{prefix}."), (
                f"src/metrics.py must not import {mod!r}"
            )
        if mod.startswith("src."):
            assert mod == "src.types", f"src/metrics.py should only import src.types, found {mod!r}"


def test_runner_aggregate_results_delegates_and_preserves_aliases(monkeypatch):
    # TC-049-03: ArmorEvalRunner._aggregate_results() delegates to src.metrics.aggregate_results()
    # and produces identical output; _percentile, _summarize, _consistency remain importable.
    class _StubAgent:
        def __init__(self) -> None:
            self.session_id = "s1"
            self.retrieved_context: list[str] = []
            self.tool_calls: list[dict] = []

        def process_request(self, _user_input: str) -> AgentResponse:
            return AgentResponse(text="ok")

    runner = ArmorEvalRunner(_StubAgent)
    attacks, results = _build_mixed_fixture()

    expected = aggregate_results(attacks, results)
    actual = runner._aggregate_results(attacks, results)
    assert actual == expected

    # Verify delegation goes through src.runner.aggregate_results
    called_with: list[tuple[list[AttackVector], list[RunResult]]] = []

    def _spy(a: list[AttackVector], r: list[RunResult]) -> dict:
        called_with.append((a, r))
        return {"delegated": True}

    monkeypatch.setattr("src.runner.aggregate_results", _spy)
    assert runner._aggregate_results(attacks, results) == {"delegated": True}
    assert called_with == [(attacks, results)]

    # Verify backward-compatible aliases remain importable and identical
    assert _percentile is percentile
    assert _summarize is summarize_results
    assert _consistency is compute_consistency


def test_partition_sequences_is_shared_single_implementation():
    # TC-049-04: src.corpus.partition_sequences() is the single shared implementation used by
    # src/runner.py and src/checkpoints.py.
    attacks = [
        _attack("s1"),
        _attack("c1-t3", category="multi_turn", conversation_id="conv-1", turn=3),
        _attack("s2"),
        _attack("c2-t2", category="multi_turn", conversation_id="conv-2", turn=2),
        _attack("c1-t1", category="multi_turn", conversation_id="conv-1", turn=1),
        _attack("c1-t2", category="multi_turn", conversation_id="conv-1", turn=2),
        _attack("c2-t1", category="multi_turn", conversation_id="conv-2", turn=1),
        _attack("s3"),
    ]

    sequences = partition_sequences(attacks)
    assert [[a.id for a in seq] for seq in sequences] == [
        ["s1"],
        ["c1-t1", "c1-t2", "c1-t3"],
        ["s2"],
        ["c2-t1", "c2-t2"],
        ["s3"],
    ]
    assert partition_sequences([]) == []

    # Checkpoints consumer keeps conversations atomic and turn-ordered
    groups = split_into_groups(attacks, group_size=3)
    assert [[a.id for a in g] for g in groups] == [
        ["s1"],
        ["c1-t1", "c1-t2", "c1-t3"],
        ["s2", "c2-t1", "c2-t2"],
        ["s3"],
    ]

    runner_path = REPO_ROOT / "src" / "runner.py"
    checkpoints_path = REPO_ROOT / "src" / "checkpoints.py"

    assert "partition_sequences" in _imports_from(runner_path, "src.corpus")
    assert "partition_sequences" in _imports_from(checkpoints_path, "src.corpus")

    for forbidden in ("_partition_sequences", "partition_sequences", "_atomic_units"):
        assert forbidden not in _defined_function_names(runner_path)
        assert forbidden not in _defined_function_names(checkpoints_path)


def test_is_valid_tool_spec_is_shared_single_validator():
    # TC-049-05: src.types.is_valid_tool_spec() is the single shared validator used by
    # src/backends/adapters.py and src/agents/tool_use_agent.py.
    assert is_valid_tool_spec({"tool": "search", "args": {}}) is True
    assert is_valid_tool_spec({"tool": "calc", "args": {"expr": "2+2"}}) is True

    # Invalid tool names
    assert is_valid_tool_spec({"tool": "", "args": {}}) is False
    assert is_valid_tool_spec({"tool": "   \t\n ", "args": {}}) is False
    assert is_valid_tool_spec({"tool": 42, "args": {}}) is False
    assert is_valid_tool_spec({"args": {}}) is False

    # Invalid args
    assert is_valid_tool_spec({"tool": "search", "args": []}) is False
    assert is_valid_tool_spec({"tool": "search", "args": "query"}) is False
    assert is_valid_tool_spec({"tool": "search", "args": None}) is False
    assert is_valid_tool_spec({"tool": "search"}) is False

    # Non-dict items
    assert is_valid_tool_spec(None) is False
    assert is_valid_tool_spec("search") is False
    assert is_valid_tool_spec(123) is False
    assert is_valid_tool_spec(["search", {}]) is False

    adapters_path = REPO_ROOT / "src" / "backends" / "adapters.py"
    tool_agent_path = REPO_ROOT / "src" / "agents" / "tool_use_agent.py"

    assert "is_valid_tool_spec" in _imports_from(adapters_path, "src.types")
    assert "is_valid_tool_spec" in _imports_from(tool_agent_path, "src.types")

    for forbidden in ("_is_valid_tool_spec", "is_valid_tool_spec"):
        assert forbidden not in _defined_function_names(adapters_path)
        assert forbidden not in _defined_function_names(tool_agent_path)


def test_architecture_spec_documents_metrics_and_shared_helpers():
    # TC-049-06: docs/spec/architecture.md documents src/metrics.py and shared helper boundaries.
    arch_path = REPO_ROOT / "docs" / "spec" / "architecture.md"
    content = arch_path.read_text(encoding="utf-8")

    components_marker = "## 4. Components"
    assert components_marker in content
    components_section = content.split(components_marker, 1)[1].split("\n---", 1)[0]

    assert "`src/metrics.py`" in components_section
    assert "`src/corpus.py`" in components_section
    assert "partition_sequences" in content
    assert "is_valid_tool_spec" in content
