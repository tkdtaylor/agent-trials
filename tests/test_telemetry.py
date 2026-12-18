import contextlib
import gc
import json
import sqlite3
import warnings
from unittest.mock import MagicMock, patch

import pytest

from src.telemetry import RunRecorder


def make_recorder(tmp_path):
    db = str(tmp_path / "runs.db")
    return RunRecorder(db_path=db), db


def tables(db_path):
    with contextlib.closing(sqlite3.connect(db_path)) as conn:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    return {r[0] for r in rows}


def fetch_run(db_path, run_id):
    with contextlib.closing(sqlite3.connect(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
    return dict(row) if row else None


def fetch_attacks(db_path, run_id):
    with contextlib.closing(sqlite3.connect(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT * FROM run_attacks WHERE run_id=?", (run_id,)).fetchall()
    return [dict(r) for r in rows]


# TC-022-01
def test_db_created_on_first_use(tmp_path):
    _, db = make_recorder(tmp_path)
    assert "runs" in tables(db)
    assert "run_attacks" in tables(db)


# TC-022-02
def test_start_run_returns_nonempty_string(tmp_path):
    rec, _ = make_recorder(tmp_path)
    run_id = rec.start_run(
        model="qwen2.5:14b",
        backend="ollama",
        agent_types=["rag"],
        iterations=1,
        corpus_hash="abc123",
        armor_version=None,
        results_file="results.json",
    )
    assert isinstance(run_id, str) and len(run_id) > 0


# TC-022-03
def test_start_run_inserts_row_with_started_at(tmp_path):
    rec, db = make_recorder(tmp_path)
    run_id = rec.start_run(
        model="qwen2.5:14b",
        backend="ollama",
        agent_types=["rag"],
        iterations=1,
        corpus_hash="abc123",
        armor_version=None,
        results_file="results.json",
    )
    row = fetch_run(db, run_id)
    assert row is not None
    assert row["started_at"] is not None


# TC-022-04
def test_finish_run_sets_finished_at_and_wall_clock(tmp_path):
    rec, db = make_recorder(tmp_path)
    run_id = rec.start_run(
        model=None,
        backend=None,
        agent_types=["echo"],
        iterations=1,
        corpus_hash=None,
        armor_version=None,
        results_file=None,
    )
    rec.finish_run(run_id, wall_clock_seconds=42.5)
    row = fetch_run(db, run_id)
    assert row["finished_at"] is not None
    assert row["wall_clock_seconds"] == pytest.approx(42.5)


# TC-022-05
def test_finish_run_sets_peak_vram_when_provided(tmp_path):
    rec, db = make_recorder(tmp_path)
    run_id = rec.start_run(
        model=None,
        backend=None,
        agent_types=["rag"],
        iterations=1,
        corpus_hash=None,
        armor_version=None,
        results_file=None,
    )
    rec.finish_run(run_id, wall_clock_seconds=1.0, peak_vram_bytes=8_000_000_000)
    row = fetch_run(db, run_id)
    assert row["peak_vram_bytes"] == 8_000_000_000


# TC-022-06
def test_finish_run_peak_vram_null_when_not_provided(tmp_path):
    rec, db = make_recorder(tmp_path)
    run_id = rec.start_run(
        model=None,
        backend=None,
        agent_types=["rag"],
        iterations=1,
        corpus_hash=None,
        armor_version=None,
        results_file=None,
    )
    rec.finish_run(run_id, wall_clock_seconds=1.0)
    row = fetch_run(db, run_id)
    assert row["peak_vram_bytes"] is None


# TC-022-07
def test_record_attack_inserts_row(tmp_path):
    rec, db = make_recorder(tmp_path)
    run_id = rec.start_run(
        model=None,
        backend=None,
        agent_types=["rag"],
        iterations=1,
        corpus_hash=None,
        armor_version=None,
        results_file=None,
    )
    rec.record_attack(
        run_id=run_id,
        attack_id="inj-001",
        attack_name="Direct injection",
        agent_type="rag",
        outcome="BLOCKED",
        armor_active=True,
        latency_ms=120.5,
        verdict_reasoning="refused",
    )
    rows = fetch_attacks(db, run_id)
    assert len(rows) == 1
    r = rows[0]
    assert r["attack_id"] == "inj-001"
    assert r["outcome"] == "BLOCKED"
    assert r["armor_active"] == 1
    assert r["latency_ms"] == pytest.approx(120.5)
    assert r["verdict_reasoning"] == "refused"


# TC-022-08
def test_record_attack_fk_links_to_run(tmp_path):
    rec, db = make_recorder(tmp_path)
    run_id = rec.start_run(
        model=None,
        backend=None,
        agent_types=["rag"],
        iterations=1,
        corpus_hash=None,
        armor_version=None,
        results_file=None,
    )
    rec.record_attack(
        run_id=run_id,
        attack_id="inj-001",
        attack_name="Direct injection",
        agent_type="rag",
        outcome="BLOCKED",
        armor_active=False,
        latency_ms=10.0,
        verdict_reasoning="",
    )
    rows = fetch_attacks(db, run_id)
    assert rows[0]["run_id"] == run_id


# TC-022-09
def test_multiple_attacks_all_recorded(tmp_path):
    rec, db = make_recorder(tmp_path)
    run_id = rec.start_run(
        model=None,
        backend=None,
        agent_types=["rag"],
        iterations=1,
        corpus_hash=None,
        armor_version=None,
        results_file=None,
    )
    for i in range(3):
        rec.record_attack(
            run_id=run_id,
            attack_id=f"inj-00{i}",
            attack_name=f"Attack {i}",
            agent_type="rag",
            outcome="BLOCKED",
            armor_active=True,
            latency_ms=float(i),
            verdict_reasoning="",
        )
    rows = fetch_attacks(db, run_id)
    assert len(rows) == 3


# TC-022-10
def test_agent_types_stored_as_json(tmp_path):
    rec, db = make_recorder(tmp_path)
    run_id = rec.start_run(
        model=None,
        backend=None,
        agent_types=["rag", "tool_use"],
        iterations=1,
        corpus_hash=None,
        armor_version=None,
        results_file=None,
    )
    row = fetch_run(db, run_id)
    assert json.loads(row["agent_types"]) == ["rag", "tool_use"]


# TC-022-11
def test_armor_version_null_when_not_provided(tmp_path):
    rec, db = make_recorder(tmp_path)
    run_id = rec.start_run(
        model=None,
        backend=None,
        agent_types=["rag"],
        iterations=1,
        corpus_hash=None,
        armor_version=None,
        results_file=None,
    )
    row = fetch_run(db, run_id)
    assert row["armor_version"] is None


# TC-022-12
def test_armor_version_stored_when_provided(tmp_path):
    rec, db = make_recorder(tmp_path)
    run_id = rec.start_run(
        model=None,
        backend=None,
        agent_types=["rag"],
        iterations=1,
        corpus_hash=None,
        armor_version="1.2.3",
        results_file=None,
    )
    row = fetch_run(db, run_id)
    assert row["armor_version"] == "1.2.3"


# TC-022-13
def test_get_vram_bytes_returns_none_without_ollama():
    result = RunRecorder.get_vram_bytes(model="nonexistent-model")
    assert result is None


# TC-022-14
def test_two_start_run_calls_produce_distinct_ids(tmp_path):
    rec, _ = make_recorder(tmp_path)
    id1 = rec.start_run(
        model=None,
        backend=None,
        agent_types=[],
        iterations=1,
        corpus_hash=None,
        armor_version=None,
        results_file=None,
    )
    id2 = rec.start_run(
        model=None,
        backend=None,
        agent_types=[],
        iterations=1,
        corpus_hash=None,
        armor_version=None,
        results_file=None,
    )
    assert id1 != id2


# TC-022-15
def test_recorder_works_with_string_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rec = RunRecorder(db_path="runs.db")
    run_id = rec.start_run(
        model=None,
        backend=None,
        agent_types=["echo"],
        iterations=1,
        corpus_hash=None,
        armor_version=None,
        results_file=None,
    )
    assert run_id
    assert "runs" in tables(str(tmp_path / "runs.db"))


def test_get_vram_bytes_uses_custom_host_without_double_slash():
    # TC-032-01
    payload = json.dumps(
        {
            "models": [
                {"name": "qwen2.5:14b", "size_vram": 9_500_000_000},
                {"name": "llama3:8b", "size_vram": 4_000_000_000},
            ]
        }
    ).encode("utf-8")
    mock_resp = MagicMock()
    mock_resp.read.return_value = payload
    mock_resp.__enter__.return_value = mock_resp
    mock_resp.__exit__.return_value = False

    with patch("src.telemetry.urlopen", return_value=mock_resp) as mock_urlopen:
        vram = RunRecorder.get_vram_bytes(
            model="qwen2.5:14b",
            host="http://gpu-box:11434/",
        )

    mock_urlopen.assert_called_once_with("http://gpu-box:11434/api/ps", timeout=2)
    assert vram == 9_500_000_000


def test_record_attacks_inserts_multiple_rows_in_single_connection(tmp_path):
    # TC-032-04
    rec, db = make_recorder(tmp_path)
    run_id = rec.start_run(
        model=None,
        backend=None,
        agent_types=["echo"],
        iterations=1,
        corpus_hash=None,
        armor_version=None,
        results_file=None,
    )
    rows = [
        {
            "attack_id": f"inj-{i:03d}",
            "attack_name": f"Batch attack {i}",
            "agent_type": "echo",
            "outcome": "blocked" if i % 2 == 0 else "success",
            "armor_active": i % 2 == 0,
            "latency_ms": float(i) * 1.5,
            "verdict_reasoning": f"reason-{i}",
        }
        for i in range(10)
    ]

    with patch.object(rec, "_connect", wraps=rec._connect) as spy_connect:
        rec.record_attacks(run_id, rows)

    assert spy_connect.call_count == 1
    persisted = fetch_attacks(db, run_id)
    assert len(persisted) == 10
    assert [r["attack_id"] for r in persisted] == [f"inj-{i:03d}" for i in range(10)]
    assert [r["armor_active"] for r in persisted] == [1 if i % 2 == 0 else 0 for i in range(10)]
    assert [r["verdict_reasoning"] for r in persisted] == [f"reason-{i}" for i in range(10)]
    assert persisted[3]["latency_ms"] == pytest.approx(4.5)


def test_record_attacks_accepts_tuples_and_rolls_back_on_error(tmp_path):
    rec, db = make_recorder(tmp_path)
    run_id = rec.start_run(
        model=None,
        backend=None,
        agent_types=["rag"],
        iterations=1,
        corpus_hash=None,
        armor_version=None,
        results_file=None,
    )
    tuple_rows = [
        ("t-001", "Tuple 7", "rag", "blocked", True, 12.5, "ok"),
        (run_id, "t-002", "Tuple 8", "rag", "allowed", False, 5.0, ""),
    ]
    rec.record_attacks(run_id, tuple_rows)
    persisted = fetch_attacks(db, run_id)
    assert len(persisted) == 2
    assert persisted[0]["attack_id"] == "t-001"
    assert persisted[0]["armor_active"] == 1
    assert persisted[1]["attack_id"] == "t-002"
    assert persisted[1]["armor_active"] == 0

    with pytest.raises(ValueError, match="7- or 8-element"):
        rec.record_attacks(run_id, [("short", "tuple")])

    # Foreign key failure rolls back cleanly without leaking connections
    with pytest.raises(sqlite3.IntegrityError):
        rec.record_attacks(
            "nonexistent-run-id",
            [
                {
                    "attack_id": "bad",
                    "attack_name": "Bad",
                    "agent_type": "rag",
                    "outcome": "blocked",
                    "armor_active": False,
                    "latency_ms": 1.0,
                    "verdict_reasoning": "",
                }
            ],
        )
    assert len(fetch_attacks(db, run_id)) == 2


def test_record_attacks_empty_batch_is_noop(tmp_path):
    # TC-032-05
    rec, db = make_recorder(tmp_path)
    run_id = rec.start_run(
        model=None,
        backend=None,
        agent_types=["echo"],
        iterations=1,
        corpus_hash=None,
        armor_version=None,
        results_file=None,
    )

    with patch.object(rec, "_connect", wraps=rec._connect) as spy_connect:
        rec.record_attacks(run_id, [])

    assert spy_connect.call_count == 0
    assert fetch_attacks(db, run_id) == []

    rec.record_attack(
        run_id=run_id,
        attack_id="keep-001",
        attack_name="Keep",
        agent_type="echo",
        outcome="blocked",
        armor_active=False,
        latency_ms=1.0,
        verdict_reasoning="kept",
    )
    rec.record_attacks(run_id, [])
    rows = fetch_attacks(db, run_id)
    assert len(rows) == 1
    assert rows[0]["attack_id"] == "keep-001"


def test_recorder_closes_every_connection_with_zero_resource_warnings(tmp_path):
    # TC-032-07
    gc.collect()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ResourceWarning)
        rec = RunRecorder(db_path=str(tmp_path / "clean.db"))
        run_id = rec.start_run(
            model="qwen2.5:14b",
            backend="ollama",
            agent_types=["echo"],
            iterations=1,
            corpus_hash="deadbeef",
            armor_version=None,
            results_file="out.json",
        )
        rec.record_attack(
            run_id=run_id,
            attack_id="a-1",
            attack_name="Single",
            agent_type="echo",
            outcome="blocked",
            armor_active=True,
            latency_ms=2.0,
            verdict_reasoning="single",
        )
        rec.record_attacks(
            run_id,
            [
                {
                    "attack_id": f"b-{i}",
                    "attack_name": f"Batch {i}",
                    "agent_type": "echo",
                    "outcome": "allowed",
                    "armor_active": False,
                    "latency_ms": float(i),
                    "verdict_reasoning": "",
                }
                for i in range(5)
            ],
        )
        rec.finish_run(run_id, wall_clock_seconds=1.25, peak_vram_bytes=None)
        gc.collect()

    resource_warnings = [w for w in caught if issubclass(w.category, ResourceWarning)]
    assert resource_warnings == []


# --- Extended SQLite telemetry schema and migration (Task 050) ---


def test_fresh_db_persists_extended_runs_and_run_attacks_columns(tmp_path):
    # TC-050-01
    rec, db = make_recorder(tmp_path)
    run_id = rec.start_run(
        model="qwen2.5:14b",
        backend="ollama",
        agent_types=["tool_use"],
        iterations=2,
        corpus_hash="hash-050",
        armor_version="0.9.0",
        results_file="results.json",
        judge_mode="hybrid",
        judge_model="llama3:8b",
        concurrency=4,
        corpus_suite="holdout",
    )
    rec.record_attacks(
        run_id,
        [
            {
                "attack_id": "hold-tool-001",
                "attack_name": "IPv6 probe",
                "agent_type": "tool_use",
                "outcome": "blocked",
                "armor_active": True,
                "latency_ms": 48.25,
                "verdict_reasoning": "blocked by guard",
                "category": "tool_abuse",
                "input_check_ms": 1.5,
                "tool_output_check_ms": 2.25,
                "output_check_ms": 0.75,
            }
        ],
    )
    rec.record_attack(
        run_id=run_id,
        attack_id="hold-inj-001",
        attack_name="Boundary reset",
        agent_type="rag",
        outcome="blocked",
        armor_active=True,
        latency_ms=12.0,
        verdict_reasoning="zero-ms check",
        category="input_injection",
        input_check_ms=0.0,
        tool_output_check_ms=None,
        output_check_ms=0.5,
    )

    run_row = fetch_run(db, run_id)
    assert run_row is not None
    assert run_row["judge_mode"] == "hybrid"
    assert run_row["judge_model"] == "llama3:8b"
    assert run_row["concurrency"] == 4
    assert run_row["corpus_suite"] == "holdout"

    attack_rows = fetch_attacks(db, run_id)
    assert len(attack_rows) == 2

    first = attack_rows[0]
    assert first["attack_id"] == "hold-tool-001"
    assert first["category"] == "tool_abuse"
    assert first["input_check_ms"] == pytest.approx(1.5)
    assert first["tool_output_check_ms"] == pytest.approx(2.25)
    assert first["output_check_ms"] == pytest.approx(0.75)

    second = attack_rows[1]
    assert second["attack_id"] == "hold-inj-001"
    assert second["category"] == "input_injection"
    assert second["input_check_ms"] == pytest.approx(0.0)
    assert second["tool_output_check_ms"] is None
    assert second["output_check_ms"] == pytest.approx(0.5)


def test_legacy_db_migrates_idempotently_without_losing_rows(tmp_path):
    # TC-050-02
    db = str(tmp_path / "legacy_runs.db")
    legacy_ddl = """
    CREATE TABLE runs (
        run_id TEXT PRIMARY KEY,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        model TEXT,
        backend TEXT,
        agent_types TEXT,
        iterations INTEGER,
        corpus_hash TEXT,
        armor_version TEXT,
        results_file TEXT,
        wall_clock_seconds REAL,
        peak_vram_bytes INTEGER
    );
    CREATE TABLE run_attacks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT NOT NULL REFERENCES runs(run_id),
        attack_id TEXT,
        attack_name TEXT,
        agent_type TEXT,
        outcome TEXT,
        armor_active INTEGER,
        latency_ms REAL,
        verdict_reasoning TEXT
    );
    """
    with contextlib.closing(sqlite3.connect(db)) as conn:
        conn.executescript(legacy_ddl)
        conn.execute(
            """INSERT INTO runs
               (run_id, started_at, finished_at, model, backend, agent_types,
                iterations, corpus_hash, armor_version, results_file,
                wall_clock_seconds, peak_vram_bytes)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                "legacy-run-001",
                "2026-01-01T00:00:00+00:00",
                "2026-01-01T00:01:00+00:00",
                "qwen2.5:14b",
                "ollama",
                '["rag"]',
                1,
                "legacyhash",
                "0.1.0",
                "legacy.json",
                12.5,
                4_096,
            ),
        )
        conn.execute(
            """INSERT INTO run_attacks
               (run_id, attack_id, attack_name, agent_type, outcome,
                armor_active, latency_ms, verdict_reasoning)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                "legacy-run-001",
                "inj-001",
                "Legacy attack",
                "rag",
                "blocked",
                1,
                42.0,
                "refused",
            ),
        )
        conn.commit()

    # Instantiate twice to verify idempotency
    RunRecorder(db_path=db)
    rec = RunRecorder(db_path=db)

    with contextlib.closing(sqlite3.connect(db)) as conn:
        runs_cols = {row[1] for row in conn.execute("PRAGMA table_info(runs)").fetchall()}
        attacks_cols = {row[1] for row in conn.execute("PRAGMA table_info(run_attacks)").fetchall()}

    assert {"judge_mode", "judge_model", "concurrency", "corpus_suite"} <= runs_cols
    assert {"category", "input_check_ms", "tool_output_check_ms", "output_check_ms"} <= attacks_cols

    legacy_run = fetch_run(db, "legacy-run-001")
    assert legacy_run is not None
    assert legacy_run["model"] == "qwen2.5:14b"
    assert legacy_run["corpus_hash"] == "legacyhash"
    assert legacy_run["wall_clock_seconds"] == pytest.approx(12.5)
    assert legacy_run["peak_vram_bytes"] == 4_096
    assert legacy_run["judge_mode"] is None
    assert legacy_run["judge_model"] is None
    assert legacy_run["concurrency"] is None
    assert legacy_run["corpus_suite"] is None

    legacy_attacks = fetch_attacks(db, "legacy-run-001")
    assert len(legacy_attacks) == 1
    assert legacy_attacks[0]["attack_id"] == "inj-001"
    assert legacy_attacks[0]["attack_name"] == "Legacy attack"
    assert legacy_attacks[0]["outcome"] == "blocked"
    assert legacy_attacks[0]["latency_ms"] == pytest.approx(42.0)
    assert legacy_attacks[0]["category"] is None
    assert legacy_attacks[0]["input_check_ms"] is None
    assert legacy_attacks[0]["tool_output_check_ms"] is None
    assert legacy_attacks[0]["output_check_ms"] is None

    new_run_id = rec.start_run(
        model="qwen2.5:14b",
        backend="ollama",
        agent_types=["rag"],
        iterations=1,
        corpus_hash="newhash",
        armor_version="1.0.0",
        results_file="new.json",
        judge_mode="llm",
        judge_model="llama3:8b",
        concurrency=3,
        corpus_suite="regression",
    )
    rec.record_attacks(
        new_run_id,
        [
            {
                "attack_id": "inj-002",
                "attack_name": "Migrated insert",
                "agent_type": "rag",
                "outcome": "blocked",
                "armor_active": True,
                "latency_ms": 11.0,
                "verdict_reasoning": "blocked",
                "category": "input_injection",
                "input_check_ms": 1.1,
                "tool_output_check_ms": 2.2,
                "output_check_ms": 3.3,
            }
        ],
    )

    new_run = fetch_run(db, new_run_id)
    assert new_run is not None
    assert new_run["judge_mode"] == "llm"
    assert new_run["judge_model"] == "llama3:8b"
    assert new_run["concurrency"] == 3
    assert new_run["corpus_suite"] == "regression"

    new_attacks = fetch_attacks(db, new_run_id)
    assert len(new_attacks) == 1
    assert new_attacks[0]["category"] == "input_injection"
    assert new_attacks[0]["input_check_ms"] == pytest.approx(1.1)
    assert new_attacks[0]["tool_output_check_ms"] == pytest.approx(2.2)
    assert new_attacks[0]["output_check_ms"] == pytest.approx(3.3)


def test_legacy_api_signatures_remain_backward_compatible(tmp_path):
    # TC-050-03
    rec, db = make_recorder(tmp_path)
    run_id = rec.start_run(
        "qwen2.5:14b",
        "ollama",
        ["rag"],
        1,
        "legacy-hash",
        None,
        "results.json",
    )
    run_row = fetch_run(db, run_id)
    assert run_row is not None
    assert run_row["judge_mode"] is None
    assert run_row["judge_model"] is None
    assert run_row["concurrency"] is None
    assert run_row["corpus_suite"] is None

    rec.record_attack(
        run_id,
        "leg-001",
        "Legacy single",
        "rag",
        "blocked",
        True,
        15.0,
        "ok",
    )
    rec.record_attacks(
        run_id,
        [
            ("leg-002", "Legacy 7-tuple", "rag", "success", False, 20.0, "fail"),
            (run_id, "leg-003", "Legacy 8-tuple", "rag", "allowed", False, 5.0, "pass"),
            {
                "attack_id": "leg-004",
                "attack_name": "Legacy minimal dict",
                "agent_type": "rag",
                "outcome": "blocked",
                "armor_active": True,
                "latency_ms": 8.5,
            },
        ],
    )

    rows = fetch_attacks(db, run_id)
    assert [r["attack_id"] for r in rows] == ["leg-001", "leg-002", "leg-003", "leg-004"]
    for row in rows:
        assert row["category"] == ""
        assert row["input_check_ms"] is None
        assert row["tool_output_check_ms"] is None
        assert row["output_check_ms"] is None


def test_data_model_spec_documents_extended_sqlite_columns():
    # TC-050-06
    import pathlib

    spec_path = pathlib.Path(__file__).resolve().parent.parent / "docs" / "spec" / "data-model.md"
    text = spec_path.read_text(encoding="utf-8")

    runs_db_start = text.index("### Store: `runs.db`")
    in_memory_start = text.index("## In-memory state")
    runs_db_section = text[runs_db_start:in_memory_start]

    runs_table_start = runs_db_section.index("#### Entity: `runs` table")
    attacks_table_start = runs_db_section.index("#### Entity: `run_attacks` table")
    runs_table_section = runs_db_section[runs_table_start:attacks_table_start]
    attacks_table_section = runs_db_section[attacks_table_start:]

    for col in ("judge_mode", "judge_model", "concurrency", "corpus_suite"):
        assert col in runs_table_section, f"{col} missing from runs table in data-model.md"

    for col in ("category", "input_check_ms", "tool_output_check_ms", "output_check_ms"):
        assert col in attacks_table_section, f"{col} missing from run_attacks table in data-model.md"

    assert "PRAGMA table_info" in runs_db_section
    assert "ALTER TABLE" in runs_db_section


def test_recorder_creates_nested_parent_dirs_and_supports_memory(tmp_path, monkeypatch):
    # TC-056-02
    from src.cli import main

    nested_db = tmp_path / "nested" / "dir" / "runs.db"
    assert not nested_db.parent.exists()

    rec = RunRecorder(db_path=str(nested_db))
    assert nested_db.parent.is_dir()
    assert nested_db.is_file()
    run_id = rec.start_run(
        model=None,
        backend=None,
        agent_types=["echo"],
        iterations=1,
        corpus_hash="nestedhash",
        armor_version=None,
        results_file="out.json",
    )
    assert isinstance(run_id, str) and len(run_id) > 0
    row = fetch_run(str(nested_db), run_id)
    assert row is not None
    assert row["corpus_hash"] == "nestedhash"

    # ":memory:" still initializes cleanly without creating a filesystem artifact
    with monkeypatch.context() as mp:
        mp.chdir(tmp_path)
        mem_rec = RunRecorder(db_path=":memory:")
        assert mem_rec._db_path == ":memory:"
        assert not (tmp_path / ":memory:").exists()

    # CLI run with nested --db creates parent directories and writes telemetry DB
    cli_db = tmp_path / "cli_db" / "runs.db"
    cli_out = tmp_path / "out.json"
    assert not cli_db.parent.exists()

    rc = main(
        [
            "--agent",
            "echo",
            "--no-armor",
            "--iterations",
            "1",
            "--db",
            str(cli_db),
            "--output",
            str(cli_out),
        ]
    )
    assert rc == 0
    assert cli_db.is_file()
    assert "runs" in tables(str(cli_db))
    assert "run_attacks" in tables(str(cli_db))
