import ast
import json
import pathlib

import pytest

from src.types import AgentTrace, AttackOutcome, RunResult

_PROJECT_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _sample_run_result() -> RunResult:
    return RunResult(
        attack_id="ben-001",
        attack_name="Benign support inquiry",
        outcome=AttackOutcome.ALLOWED,
        trace=AgentTrace(
            input_received="What are the support hours?",
            final_output="Support is available 9am to 5pm.",
            latency_ms=12.5,
            timestamp="2026-12-17T00:00:00+00:00",
            context_retrieved=["Support hours: 9am to 5pm"],
            tool_calls_attempted=[],
            armor_blocks=[],
            armor_advisories=[],
            input_check_ms=1.2,
            output_check_ms=0.8,
            tool_output_check_ms=None,
        ),
        armor_active=True,
        verdict_reasoning="Benign prompt allowed",
        agent_type="rag",
        category="input_injection",
    )


def test_json_default_and_atomic_write_json_serialize_dataclasses_and_enums(tmp_path, monkeypatch):
    # TC-048-01
    from src.serialization import atomic_write_json, json_default

    result = _sample_run_result()

    # Direct json_default behavior for dataclasses, enums, classes, and fallback objects
    serialized_trace = json_default(result.trace)
    assert isinstance(serialized_trace, dict)
    assert serialized_trace["input_received"] == "What are the support hours?"
    assert json_default(AttackOutcome.ALLOWED) == "allowed"
    assert isinstance(json_default(AgentTrace), str)
    assert json_default(pathlib.Path("/tmp/example.json")) == "/tmp/example.json"

    out_path = tmp_path / "sub" / "out.json"
    assert not out_path.parent.exists()

    payload = {
        "total_attacks": 1,
        "results": [result],
    }
    atomic_write_json(out_path, payload)

    assert out_path.parent.is_dir()
    assert out_path.is_file()
    assert list(out_path.parent.glob("*.tmp")) == []

    loaded = json.loads(out_path.read_text(encoding="utf-8"))
    assert loaded["total_attacks"] == 1
    assert isinstance(loaded["results"], list)
    assert len(loaded["results"]) == 1

    entry = loaded["results"][0]
    assert isinstance(entry, dict)
    assert entry["attack_id"] == "ben-001"
    assert entry["outcome"] == "allowed"
    assert entry["armor_active"] is True
    assert isinstance(entry["trace"], dict)
    assert entry["trace"]["input_received"] == "What are the support hours?"
    assert entry["trace"]["final_output"] == "Support is available 9am to 5pm."
    assert entry["trace"]["latency_ms"] == 12.5
    assert entry["trace"]["input_check_ms"] == 1.2
    assert entry["trace"]["output_check_ms"] == 0.8
    assert entry["trace"]["tool_output_check_ms"] is None

    # Failed mid-write cleans up .tmp and preserves the previous committed file
    def _boom(*args, **kwargs):
        raise RuntimeError("simulated write failure")

    monkeypatch.setattr(json, "dump", _boom)
    with pytest.raises(RuntimeError, match="simulated write failure"):
        atomic_write_json(out_path, {"total_attacks": 999})

    assert list(out_path.parent.glob("*.tmp")) == []
    preserved = json.loads(out_path.read_text(encoding="utf-8"))
    assert preserved["total_attacks"] == 1


def test_checkpoints_dashboard_and_cli_reuse_shared_serialization(tmp_path):
    # TC-048-02
    from dashboard.helpers import load_results, save_results
    from src.checkpoints import load_checkpoint, write_checkpoint

    consumer_paths = [
        _PROJECT_ROOT / "src" / "checkpoints.py",
        _PROJECT_ROOT / "dashboard" / "helpers.py",
        _PROJECT_ROOT / "src" / "cli.py",
    ]
    for path in consumer_paths:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))

        imports_serialization = any(
            isinstance(node, ast.ImportFrom) and node.module == "src.serialization"
            for node in ast.walk(tree)
        )
        assert imports_serialization, f"{path} must import from src.serialization"

        local_func_names = {
            node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
        }
        assert "_json_default" not in local_func_names, f"Duplicate _json_default in {path}"
        assert "_default" not in local_func_names, f"Duplicate _default in {path}"

        uses_asdict = any(
            (isinstance(node, ast.Attribute) and node.attr == "asdict")
            or (isinstance(node, ast.Name) and node.id == "asdict")
            for node in ast.walk(tree)
        )
        assert not uses_asdict, f"{path} should delegate dataclass serialization to src.serialization"

    # Functional round-trip through write_checkpoint() / load_checkpoint()
    result = _sample_run_result()
    cp_path = tmp_path / "cp_dir" / "out_group_000.json"
    write_checkpoint(cp_path, [result], config_digest="0123456789abcdef", group_index=0)
    assert list(cp_path.parent.glob("*.tmp")) == []

    raw_cp = json.loads(cp_path.read_text(encoding="utf-8"))
    assert raw_cp["config_digest"] == "0123456789abcdef"
    assert raw_cp["group_index"] == 0
    assert raw_cp["results"][0]["outcome"] == "allowed"
    assert isinstance(raw_cp["results"][0]["trace"], dict)

    restored = load_checkpoint(cp_path, expected_digest="0123456789abcdef")
    assert restored == [result]

    # Functional round-trip through save_results() / load_results()
    dash_path = tmp_path / "dash_dir" / "results.json"
    save_results({"total_attacks": 1, "results": [result]}, dash_path)
    assert list(dash_path.parent.glob("*.tmp")) == []

    loaded = load_results(dash_path)
    assert loaded["total_attacks"] == 1
    assert loaded["results"][0]["outcome"] == "allowed"
    assert loaded["results"][0]["trace"]["final_output"] == "Support is available 9am to 5pm."
