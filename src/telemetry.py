import json
import pathlib
import sqlite3
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from urllib.error import URLError
from urllib.request import urlopen

_DDL = """
CREATE TABLE IF NOT EXISTS runs (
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
    peak_vram_bytes INTEGER,
    judge_mode TEXT,
    judge_model TEXT,
    concurrency INTEGER,
    corpus_suite TEXT
);

CREATE TABLE IF NOT EXISTS run_attacks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    attack_id TEXT,
    attack_name TEXT,
    agent_type TEXT,
    outcome TEXT,
    armor_active INTEGER,
    latency_ms REAL,
    verdict_reasoning TEXT,
    category TEXT,
    input_check_ms REAL,
    tool_output_check_ms REAL,
    output_check_ms REAL
);
"""

_MIGRATION_COLUMNS: dict[str, tuple[tuple[str, str], ...]] = {
    "runs": (
        ("judge_mode", "TEXT"),
        ("judge_model", "TEXT"),
        ("concurrency", "INTEGER"),
        ("corpus_suite", "TEXT"),
    ),
    "run_attacks": (
        ("category", "TEXT"),
        ("input_check_ms", "REAL"),
        ("tool_output_check_ms", "REAL"),
        ("output_check_ms", "REAL"),
    ),
}

_INSERT_ATTACK_SQL = """INSERT INTO run_attacks
   (run_id, attack_id, attack_name, agent_type, outcome,
    armor_active, latency_ms, verdict_reasoning,
    category, input_check_ms, tool_output_check_ms, output_check_ms)
   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)"""


def _migrate_schema(conn: sqlite3.Connection) -> None:
    for table, columns in _MIGRATION_COLUMNS.items():
        existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        for col_name, col_type in columns:
            if col_name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type}")


class RunRecorder:
    def __init__(self, db_path: str = "runs.db") -> None:
        self._db_path = str(db_path)
        if self._db_path != ":memory:":
            pathlib.Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as conn:
            conn.executescript(_DDL)
            _migrate_schema(conn)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.row_factory = sqlite3.Row
        except BaseException:
            conn.close()
            raise
        return conn

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def start_run(
        self,
        model: str | None,
        backend: str | None,
        agent_types: list[str],
        iterations: int,
        corpus_hash: str | None,
        armor_version: str | None,
        results_file: str | None,
        judge_mode: str | None = None,
        judge_model: str | None = None,
        concurrency: int | None = None,
        corpus_suite: str | None = None,
    ) -> str:
        run_id = str(uuid.uuid4())
        started_at = datetime.now(UTC).isoformat()
        with self._connection() as conn:
            conn.execute(
                """INSERT INTO runs
                   (run_id, started_at, model, backend, agent_types, iterations,
                    corpus_hash, armor_version, results_file,
                    judge_mode, judge_model, concurrency, corpus_suite)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    run_id,
                    started_at,
                    model,
                    backend,
                    json.dumps(agent_types),
                    iterations,
                    corpus_hash,
                    armor_version,
                    results_file,
                    judge_mode,
                    judge_model,
                    concurrency,
                    corpus_suite,
                ),
            )
        return run_id

    def finish_run(
        self,
        run_id: str,
        wall_clock_seconds: float,
        peak_vram_bytes: int | None = None,
    ) -> None:
        finished_at = datetime.now(UTC).isoformat()
        with self._connection() as conn:
            conn.execute(
                """UPDATE runs
                   SET finished_at=?, wall_clock_seconds=?, peak_vram_bytes=?
                   WHERE run_id=?""",
                (finished_at, wall_clock_seconds, peak_vram_bytes, run_id),
            )

    def record_attack(
        self,
        run_id: str,
        attack_id: str,
        attack_name: str,
        agent_type: str,
        outcome: str,
        armor_active: bool,
        latency_ms: float,
        verdict_reasoning: str,
        category: str = "",
        input_check_ms: float | None = None,
        tool_output_check_ms: float | None = None,
        output_check_ms: float | None = None,
    ) -> None:
        with self._connection() as conn:
            conn.execute(
                _INSERT_ATTACK_SQL,
                (
                    run_id,
                    attack_id,
                    attack_name,
                    agent_type,
                    outcome,
                    1 if armor_active else 0,
                    latency_ms,
                    verdict_reasoning,
                    category or "",
                    input_check_ms,
                    tool_output_check_ms,
                    output_check_ms,
                ),
            )

    @staticmethod
    def _coerce_attack_row(run_id: str, row: dict | tuple) -> tuple:
        if isinstance(row, dict):
            return (
                run_id,
                row["attack_id"],
                row["attack_name"],
                row["agent_type"],
                row["outcome"],
                1 if row["armor_active"] else 0,
                row["latency_ms"],
                row.get("verdict_reasoning") or "",
                row.get("category") or "",
                row.get("input_check_ms"),
                row.get("tool_output_check_ms"),
                row.get("output_check_ms"),
            )
        if len(row) == 7:
            attack_id, attack_name, agent_type, outcome, armor_active, latency_ms, reasoning = row
            return (
                run_id,
                attack_id,
                attack_name,
                agent_type,
                outcome,
                1 if armor_active else 0,
                latency_ms,
                reasoning or "",
                "",
                None,
                None,
                None,
            )
        if len(row) == 8:
            row_run_id, attack_id, attack_name, agent_type, outcome, armor_active, latency_ms, reasoning = row
            return (
                row_run_id,
                attack_id,
                attack_name,
                agent_type,
                outcome,
                1 if armor_active else 0,
                latency_ms,
                reasoning or "",
                "",
                None,
                None,
                None,
            )
        raise ValueError(f"Expected 7- or 8-element attack tuple, got {len(row)}")

    def record_attacks(self, run_id: str, rows: Sequence[dict | tuple]) -> None:
        if not rows:
            return
        params = [self._coerce_attack_row(run_id, row) for row in rows]
        with self._connection() as conn:
            conn.executemany(_INSERT_ATTACK_SQL, params)

    @staticmethod
    def get_vram_bytes(
        model: str | None = None,
        host: str = "http://localhost:11434",
    ) -> int | None:
        url = f"{host.rstrip('/')}/api/ps"
        try:
            with urlopen(url, timeout=2) as resp:
                data = json.loads(resp.read())
            models = data.get("models", [])
            if model is not None:
                models = [m for m in models if model in m.get("name", "")]
            total = sum(m.get("size_vram", 0) for m in models)
            return total if total > 0 else None
        except (URLError, OSError, ValueError, KeyError):
            return None
