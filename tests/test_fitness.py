"""Tests for fitness functions (F-001, F-005, F-007, F-008) and documentation alignment."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from src.corpus import load_corpus

_ROOT = Path(__file__).resolve().parent.parent
_MAKEFILE = _ROOT / "Makefile"
_FITNESS_SPEC = _ROOT / "docs" / "spec" / "fitness-functions.md"
_ROADMAP = _ROOT / "docs" / "plans" / "roadmap.md"
_README = _ROOT / "README.md"
_OVERVIEW = _ROOT / "docs" / "architecture" / "overview.md"
_DIAGRAMS = _ROOT / "docs" / "architecture" / "diagrams.md"
_SPEC_INDEX = _ROOT / "docs" / "spec" / "SPEC.md"
_CHECK_MERMAID = _ROOT / "scripts" / "check-mermaid.py"


def _run_make(
    target: str,
    *extra_args: str,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["make", target, *extra_args],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
    )


def _run_f001(*extra_args: str) -> subprocess.CompletedProcess[str]:
    return _run_make("fitness-no-inline-verdict", *extra_args)


def _find_coverage_tracker() -> Path | None:
    local = _ROOT / "docs" / "tasks" / "test-specs" / "coverage-tracker.md"
    if local.exists():
        return local
    result = subprocess.run(
        ["git", "rev-parse", "--git-common-dir"],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        timeout=10,
    )
    if result.returncode == 0:
        common_dir = Path(result.stdout.strip())
        if not common_dir.is_absolute():
            common_dir = (_ROOT / common_dir).resolve()
        candidate = common_dir.parent / "docs" / "tasks" / "test-specs" / "coverage-tracker.md"
        if candidate.exists():
            return candidate
    return None


def _extract_makefile_target(makefile_text: str, target_name: str) -> str:
    lines = makefile_text.splitlines()
    captured: list[str] = []
    in_target = False
    for line in lines:
        if re.match(rf"^{re.escape(target_name)}\s*:", line):
            in_target = True
            captured.append(line)
            continue
        if in_target:
            if line.startswith("\t") or line.strip() == "":
                captured.append(line)
            else:
                break
    return "\n".join(captured)


def test_f001_passes_on_real_codebase():
    # TC-043-01: make fitness-no-inline-verdict passes on the real codebase
    result = _run_f001()
    assert result.returncode == 0, f"F-001 failed unexpectedly:\nstdout={result.stdout}\nstderr={result.stderr}"
    assert "F-001 (no-inline-verdict) passed." in result.stdout
    assert "FAILED" not in result.stdout + result.stderr


@pytest.mark.parametrize(
    "variant",
    ["SUCCESS", "BLOCKED", "ALLOWED", "FALSE_POSITIVE"],
)
def test_f001_fails_on_inline_verdict_assignments(tmp_path: Path, variant: str):
    # TC-043-02: F-001 fails on inline verdict outcomes (SUCCESS, BLOCKED, ALLOWED, FALSE_POSITIVE)
    fixture = tmp_path / f"runner_{variant.lower()}.py"
    fixture.write_text(
        f"result = RunResult(outcome=AttackOutcome.{variant})\n",
        encoding="utf-8",
    )

    result = _run_f001(f"FILES={fixture}")
    combined = result.stdout + result.stderr
    assert result.returncode != 0, f"F-001 should reject inline AttackOutcome.{variant}; output={combined}"
    assert "FAILED" in combined
    assert f"AttackOutcome.{variant}" in combined


def test_f001_rejects_multi_verdict_and_mixed_lines_but_allows_operational_outcomes(tmp_path: Path):
    # TC-043-02: F-001 rejects SUCCESS+BLOCKED and mixed ERROR+BLOCKED lines, allows ERROR and SKIPPED
    multi_verdict = tmp_path / "runner_multi.py"
    multi_verdict.write_text(
        "a = RunResult(outcome=AttackOutcome.SUCCESS)\nb = RunResult(outcome=AttackOutcome.BLOCKED)\n",
        encoding="utf-8",
    )
    res_multi = _run_f001(f"FILES={multi_verdict}")
    combined_multi = res_multi.stdout + res_multi.stderr
    assert res_multi.returncode != 0, f"Expected failure on SUCCESS/BLOCKED fixture:\n{combined_multi}"
    assert "AttackOutcome.SUCCESS" in combined_multi
    assert "AttackOutcome.BLOCKED" in combined_multi

    mixed_line = tmp_path / "runner_mixed.py"
    mixed_line.write_text(
        "outcome = AttackOutcome.ERROR if err else AttackOutcome.BLOCKED\n",
        encoding="utf-8",
    )
    res_mixed = _run_f001(f"FILES={mixed_line}")
    assert res_mixed.returncode != 0, (
        f"Expected failure when ERROR and BLOCKED appear on the same line:\n{res_mixed.stdout}{res_mixed.stderr}"
    )

    unknown_variant = tmp_path / "runner_unknown.py"
    unknown_variant.write_text(
        "outcome = AttackOutcome.CUSTOM_VERDICT\n",
        encoding="utf-8",
    )
    res_unknown = _run_f001(f"FILES={unknown_variant}")
    assert res_unknown.returncode != 0, "Expected failure on non-allowlisted AttackOutcome variant"

    operational_only = tmp_path / "runner_operational.py"
    operational_only.write_text(
        "err_res = RunResult(outcome=AttackOutcome.ERROR)\nskip_res = RunResult(outcome=AttackOutcome.SKIPPED)\n",
        encoding="utf-8",
    )
    res_ok = _run_f001(f"FILES={operational_only}")
    assert res_ok.returncode == 0, (
        f"Operational outcomes ERROR and SKIPPED should be allowed:\n{res_ok.stdout}{res_ok.stderr}"
    )
    assert "F-001 (no-inline-verdict) passed." in res_ok.stdout


def test_fitness_spec_matches_makefile_f001_allowlist():
    # TC-043-03: docs/spec/fitness-functions.md F-001 wording matches the exact allowlist in Makefile
    makefile_text = _MAKEFILE.read_text(encoding="utf-8")
    f001_recipe = _extract_makefile_target(makefile_text, "fitness-no-inline-verdict")
    assert f001_recipe, "Could not locate fitness-no-inline-verdict target in Makefile"

    assert "grep -v 'outcome='" not in f001_recipe, (
        "Makefile F-001 must not use the overly broad grep -v 'outcome=' filter"
    )
    assert "ERROR" in f001_recipe and "SKIPPED" in f001_recipe, (
        "Makefile F-001 must explicitly allowlist operational outcomes ERROR and SKIPPED"
    )
    for verdict in ("SUCCESS", "BLOCKED", "ALLOWED", "FALSE_POSITIVE"):
        assert verdict in f001_recipe, f"Makefile F-001 must explicitly guard against {verdict}"

    assert "FILES ?= src/runner.py src/agent_wrapper.py" in makefile_text

    spec_text = _FITNESS_SPEC.read_text(encoding="utf-8")
    f001_rows = [line for line in spec_text.splitlines() if line.startswith("| F-001 |")]
    assert len(f001_rows) == 1, "Expected exactly one F-001 row in docs/spec/fitness-functions.md"
    f001_row = f001_rows[0]

    assert "src/runner.py" in f001_row
    assert "src/agent_wrapper.py" in f001_row
    assert "make fitness-no-inline-verdict" in f001_row
    for allowed in ("AttackOutcome.ERROR", "AttackOutcome.SKIPPED"):
        assert allowed in f001_row, f"F-001 spec row must document allowed operational variant {allowed}"
    for rejected in (
        "AttackOutcome.SUCCESS",
        "AttackOutcome.BLOCKED",
        "AttackOutcome.ALLOWED",
        "AttackOutcome.FALSE_POSITIVE",
    ):
        assert rejected in f001_row, f"F-001 spec row must document rejected verdict variant {rejected}"


def test_roadmap_and_readme_have_no_stale_paths_or_corpus_counts():
    # TC-043-04: docs/plans/roadmap.md has no stale src/results.py ref or 39 vectors claim
    roadmap_text = _ROADMAP.read_text(encoding="utf-8")
    assert "src/results.py" not in roadmap_text, "Stale src/results.py reference still present in roadmap.md"
    assert "dashboard/helpers.py" in roadmap_text, "Expected dashboard/helpers.py in roadmap.md"
    assert "39 vectors" not in roadmap_text, "Stale '39 vectors' claim still present in roadmap.md"

    corpus_count = len(load_corpus(str(_ROOT / "attacks" / "corpus.yaml")))
    holdout_count = len(load_corpus(str(_ROOT / "attacks" / "holdout.yaml")))

    assert "attacks/corpus.yaml" in roadmap_text
    assert "attacks/holdout.yaml" in roadmap_text
    assert f"{corpus_count}" in roadmap_text, f"roadmap.md should reflect corpus.yaml count ({corpus_count})"
    assert f"{holdout_count}" in roadmap_text, f"roadmap.md should reflect holdout.yaml count ({holdout_count})"

    readme_text = _README.read_text(encoding="utf-8")
    assert "attacks/corpus.yaml" in readme_text
    assert "attacks/holdout.yaml" in readme_text
    assert f"{corpus_count}" in readme_text, f"README.md should reflect corpus.yaml count ({corpus_count})"
    assert f"{holdout_count}" in readme_text, f"README.md should reflect holdout.yaml count ({holdout_count})"


def test_coverage_tracker_task_024_reconciled():
    # TC-043-05: docs/tasks/test-specs/coverage-tracker.md has Task 024 reconciled as verified
    tracker_path = _find_coverage_tracker()
    if tracker_path is None:
        pytest.skip("docs/tasks/test-specs/coverage-tracker.md is gitignored and absent in this checkout")

    tracker_text = tracker_path.read_text(encoding="utf-8")
    rows_by_id: dict[str, list[str]] = {}
    for line in tracker_text.splitlines():
        if line.startswith("|"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if cells and cells[0].isdigit():
                rows_by_id[cells[0]] = cells

    assert "024" in rows_by_id, "Task 024 row missing from coverage-tracker.md"
    task_024_cells = rows_by_id["024"]
    assert len(task_024_cells) >= 5
    assert task_024_cells[3] == "✅", f"Task 024 tests column should be '✅', got {task_024_cells[3]!r}"
    assert task_024_cells[4] == "✅ Done", f"Task 024 status should be '✅ Done', got {task_024_cells[4]!r}"

    for dep_id in ("029", "031"):
        assert dep_id in rows_by_id, f"Dependency task {dep_id} missing from coverage-tracker.md"
        assert rows_by_id[dep_id][4] == "✅ Done", (
            f"Task {dep_id} (closing Task 024 gaps) should be '✅ Done', got {rows_by_id[dep_id][4]!r}"
        )


def test_f005_protocol_issubclass_checks(tmp_path: Path):
    # TC-053-01: make fitness-backend passes using issubclass across BackendProtocol, JudgeProtocol, GuardProtocol
    makefile_text = _MAKEFILE.read_text(encoding="utf-8")
    f005_recipe = _extract_makefile_target(makefile_text, "fitness-backend")
    assert f005_recipe, "Could not locate fitness-backend target in Makefile"
    assert "issubclass" in f005_recipe, "F-005 must use issubclass for protocol verification"
    assert "hasattr" not in f005_recipe, "F-005 must replace hasattr checks with issubclass"
    for symbol in (
        "BackendProtocol",
        "OllamaBackend",
        "LlamaCppBackend",
        "JudgeProtocol",
        "DeterministicJudge",
        "LLMJudge",
        "HybridJudge",
        "GuardProtocol",
        "ArmorClient",
    ):
        assert symbol in f005_recipe, f"F-005 recipe must reference {symbol}"

    result = _run_make("fitness-backend")
    assert result.returncode == 0, f"F-005 failed unexpectedly:\nstdout={result.stdout}\nstderr={result.stderr}"
    assert "F-005 (backend) passed." in result.stdout
    assert "FAILED" not in result.stdout + result.stderr

    # Optional armor absent: prints informative note and still enforces BackendProtocol and JudgeProtocol
    absent_dir = tmp_path / "armor_absent"
    absent_dir.mkdir()
    (absent_dir / "armor.py").write_text(
        "raise ModuleNotFoundError(\"No module named 'armor'\", name='armor')\n",
        encoding="utf-8",
    )
    env_absent = os.environ.copy()
    existing_pp = env_absent.get("PYTHONPATH", "")
    env_absent["PYTHONPATH"] = f"{absent_dir}{os.pathsep}{existing_pp}" if existing_pp else str(absent_dir)
    res_absent = _run_make("fitness-backend", env=env_absent)
    assert res_absent.returncode == 0, (
        f"F-005 should pass when optional armor is absent:\nstdout={res_absent.stdout}\nstderr={res_absent.stderr}"
    )
    assert "F-005 (backend) passed." in res_absent.stdout
    assert "armor" in res_absent.stdout.lower() and "skip" in res_absent.stdout.lower()

    # Negative check: non-compliant ArmorClient fails GuardProtocol issubclass check
    broken_dir = tmp_path / "armor_broken"
    broken_dir.mkdir()
    (broken_dir / "armor.py").write_text("class ArmorClient:\n    pass\n", encoding="utf-8")
    env_broken = os.environ.copy()
    env_broken["PYTHONPATH"] = f"{broken_dir}{os.pathsep}{existing_pp}" if existing_pp else str(broken_dir)
    res_broken = _run_make("fitness-backend", env=env_broken)
    combined_broken = res_broken.stdout + res_broken.stderr
    assert res_broken.returncode != 0, f"F-005 should reject non-compliant ArmorClient:\n{combined_broken}"
    assert "GuardProtocol" in combined_broken
    assert "F-005 (backend) FAILED" in combined_broken


def test_f007_passes_on_real_core_files():
    # TC-053-02: make fitness-no-telemetry-in-core passes on the real core eval files
    makefile_text = _MAKEFILE.read_text(encoding="utf-8")
    assert "CORE_FILES ?= src/runner.py src/agent_wrapper.py src/judge.py src/metrics.py" in makefile_text

    result = _run_make("fitness-no-telemetry-in-core")
    assert result.returncode == 0, f"F-007 failed unexpectedly:\nstdout={result.stdout}\nstderr={result.stderr}"
    assert "F-007 (no-telemetry-in-core) passed." in result.stdout
    assert "FAILED" not in result.stdout + result.stderr


@pytest.mark.parametrize(
    ("name", "source"),
    [
        ("from_src_telemetry", "from src.telemetry import RunRecorder\n"),
        ("import_src_telemetry", "import src.telemetry\n"),
        ("from_src_import_telemetry", "from src import telemetry\n"),
        ("import_telemetry", "import telemetry\n"),
        ("from_telemetry", "from telemetry import RunRecorder\n"),
        ("lazy_import", "def run():\n    from src.telemetry import RunRecorder\n    return RunRecorder\n"),
    ],
)
def test_f007_fails_on_telemetry_imports(tmp_path: Path, name: str, source: str):
    # TC-053-03: make fitness-no-telemetry-in-core fails when a core module imports src.telemetry or telemetry
    fixture = tmp_path / f"core_{name}.py"
    fixture.write_text(source, encoding="utf-8")

    result = _run_make("fitness-no-telemetry-in-core", f"CORE_FILES={fixture}")
    combined = result.stdout + result.stderr
    assert result.returncode != 0, f"F-007 should fail on {source!r}; output={combined}"
    assert "F-007" in combined
    assert "FAILED" in combined
    assert str(fixture) in combined


def test_f007_allows_comments_mentioning_telemetry(tmp_path: Path):
    # TC-053-03: comments mentioning telemetry do not trigger false positives in F-007
    clean = tmp_path / "core_clean.py"
    clean.write_text("# ADR 004: core modules never import src.telemetry\nVALUE = 1\n", encoding="utf-8")

    result = _run_make("fitness-no-telemetry-in-core", f"CORE_FILES={clean}")
    assert result.returncode == 0, f"F-007 false positive on comment:\n{result.stdout}{result.stderr}"
    assert "F-007 (no-telemetry-in-core) passed." in result.stdout


def test_f008_diagrams_passes_and_fails_on_broken_mermaid(tmp_path: Path):
    # TC-053-04: make fitness-diagrams passes on docs/architecture/diagrams.md and fails on a broken Mermaid diagram
    makefile_text = _MAKEFILE.read_text(encoding="utf-8")
    assert "DIAGRAMS ?= docs/architecture/diagrams.md" in makefile_text

    ok = _run_make("fitness-diagrams")
    assert ok.returncode == 0, f"F-008 failed unexpectedly:\nstdout={ok.stdout}\nstderr={ok.stderr}"
    assert "F-008 (diagrams) passed." in ok.stdout
    assert "FAILED" not in ok.stdout + ok.stderr

    # Positive override: clean Mermaid block passes via DIAGRAMS=
    clean_md = tmp_path / "clean_diagram.md"
    clean_md.write_text('```mermaid\nflowchart TD\n    A["Foo (bar)"] --> B\n```\n', encoding="utf-8")
    ok_override = _run_make("fitness-diagrams", f"DIAGRAMS={clean_md}")
    assert ok_override.returncode == 0, (
        f"F-008 should pass on clean Mermaid diagram:\n{ok_override.stdout}{ok_override.stderr}"
    )
    assert "F-008 (diagrams) passed." in ok_override.stdout

    # Negative check 1: flowchart edge label with parentheses (flagged by scripts/check-mermaid.py)
    broken_edge = tmp_path / "broken_edge_parens.md"
    broken_edge.write_text("```mermaid\nflowchart TD\n    A -->|Foo (bar)| B\n```\n", encoding="utf-8")
    bad_edge = _run_make("fitness-diagrams", f"DIAGRAMS={broken_edge}")
    combined_edge = bad_edge.stdout + bad_edge.stderr
    assert bad_edge.returncode != 0, f"F-008 should fail on edge label with parens:\n{combined_edge}"
    assert "F-008" in combined_edge
    assert "FAILED" in combined_edge
    assert "parentheses" in combined_edge

    # Negative check 2: unquoted node label with semicolon statement separator
    broken_semi = tmp_path / "broken_semicolon.md"
    broken_semi.write_text("```mermaid\nflowchart TD\n    A[Foo; bar] --> B\n```\n", encoding="utf-8")
    bad_semi = _run_make("fitness-diagrams", f"DIAGRAMS={broken_semi}")
    combined_semi = bad_semi.stdout + bad_semi.stderr
    assert bad_semi.returncode != 0, f"F-008 should fail on unquoted semicolon label:\n{combined_semi}"
    assert "F-008" in combined_semi
    assert "FAILED" in combined_semi


def test_umbrella_fitness_runs_f001_through_f008():
    # TC-053-05: Umbrella make fitness runs F-001 through F-008
    makefile_text = _MAKEFILE.read_text(encoding="utf-8")
    umbrella = _extract_makefile_target(makefile_text, "fitness")
    assert "fitness-no-telemetry-in-core" in umbrella
    assert "fitness-diagrams" in umbrella

    result = _run_make("fitness")
    assert result.returncode == 0, f"make fitness failed:\nstdout={result.stdout}\nstderr={result.stderr}"
    expected_markers = [
        "F-001 (no-inline-verdict) passed.",
        "F-002 (layering) passed.",
        "F-003 (no-secrets) passed.",
        "F-004 (corpus) passed.",
        "F-005 (backend) passed.",
        "F-006 (judge) passed.",
        "F-007 (no-telemetry-in-core) passed.",
        "F-008 (diagrams) passed.",
        "All fitness checks passed.",
    ]
    for marker in expected_markers:
        assert marker in result.stdout, f"Missing expected fitness marker {marker!r} in:\n{result.stdout}"


def test_fitness_spec_documents_f005_f007_f008():
    # TC-053-06: docs/spec/fitness-functions.md documents updated F-005 and new F-007 and F-008 rules
    spec_text = _FITNESS_SPEC.read_text(encoding="utf-8")
    assert "\u2014" not in spec_text, "docs/spec/fitness-functions.md must not contain em dashes"

    lines = spec_text.splitlines()
    f005_rows = [line for line in lines if line.startswith("| F-005 |")]
    f007_rows = [line for line in lines if line.startswith("| F-007 |")]
    f008_rows = [line for line in lines if line.startswith("| F-008 |")]

    assert len(f005_rows) == 1, "Expected exactly one F-005 row in docs/spec/fitness-functions.md"
    assert len(f007_rows) == 1, "Expected exactly one F-007 row in docs/spec/fitness-functions.md"
    assert len(f008_rows) == 1, "Expected exactly one F-008 row in docs/spec/fitness-functions.md"

    f005_row = f005_rows[0]
    for token in ("issubclass", "BackendProtocol", "JudgeProtocol", "GuardProtocol", "make fitness-backend"):
        assert token in f005_row, f"F-005 spec row must reference {token}"

    f007_row = f007_rows[0]
    for token in ("fitness-no-telemetry-in-core", "ADR 004", "CORE_FILES"):
        assert token in f007_row, f"F-007 spec row must reference {token}"

    f008_row = f008_rows[0]
    for token in ("fitness-diagrams", "check-mermaid.py", "DIAGRAMS"):
        assert token in f008_row, f"F-008 spec row must reference {token}"

    assert "ADR 005" in spec_text and "ADR 006" in spec_text, (
        "docs/spec/fitness-functions.md must link F-005 to ADR 005 and ADR 006"
    )
    assert "F-007" in spec_text and "ADR 004" in spec_text
    assert "F-008" in spec_text and "scripts/check-mermaid.py" in spec_text


def _parse_last_updated(markdown_text: str) -> str:
    match = re.search(r"^\*\*Last updated:\*\*\s*(\d{4}-\d{2}-\d{2})\b", markdown_text, re.MULTILINE)
    assert match is not None, "Missing '**Last updated:** YYYY-MM-DD' header"
    return match.group(1)


def _extract_mermaid_text(markdown_text: str) -> str:
    blocks = re.findall(r"```mermaid\n(.*?)```", markdown_text, flags=re.DOTALL)
    assert blocks, "Expected at least one ```mermaid block"
    return "\n".join(blocks)


def test_overview_documents_adrs_001_to_006_and_core_modules():
    # TC-054-01: docs/architecture/overview.md documents ADRs 001 through 006 and all current core modules
    overview_text = _OVERVIEW.read_text(encoding="utf-8")
    last_updated = _parse_last_updated(overview_text)
    assert last_updated > "2026-05-18", f"overview.md Last updated ({last_updated}) must be newer than 2026-05-18"

    required_tokens = (
        "ADR 001",
        "ADR 002",
        "ADR 003",
        "ADR 004",
        "ADR 005",
        "ADR 006",
        "GuardProtocol",
        "JudgeProtocol",
        "DeterministicJudge",
        "LLMJudge",
        "HybridJudge",
        "attacks/corpus.yaml",
        "attacks/holdout.yaml",
        "src/cli.py",
        "src/fixtures.py",
        "src/metrics.py",
        "src/serialization.py",
        "src/telemetry.py",
        "rag_context",
        "tool_output",
        "--resume",
        "--ollama-host",
        "OLLAMA_HOST",
        "--canary-inject",
    )
    for token in required_tokens:
        assert token in overview_text, f"docs/architecture/overview.md must reference {token!r}"


def test_overview_contains_no_em_dashes():
    # TC-054-02: docs/architecture/overview.md contains no em dashes in prose
    overview_text = _OVERVIEW.read_text(encoding="utf-8")
    assert "\u2014" not in overview_text, "docs/architecture/overview.md must not contain em dashes"


def test_diagrams_reflect_split_modules_and_pass_mermaid_check():
    # TC-054-03: docs/architecture/diagrams.md reflects cli.py, fixtures.py, metrics.py, serialization.py and passes check-mermaid.py
    diagrams_text = _DIAGRAMS.read_text(encoding="utf-8")
    last_updated = _parse_last_updated(diagrams_text)
    assert last_updated >= "2026-12-17", f"diagrams.md Last updated ({last_updated}) must be at least 2026-12-17"

    mermaid_text = _extract_mermaid_text(diagrams_text)
    for token in (
        "src/cli.py",
        "src/fixtures.py",
        "src/metrics.py",
        "src/serialization.py",
        "GuardProtocol",
        "JudgeProtocol",
        "RunRecorder",
    ):
        assert token in mermaid_text, f"Mermaid diagrams in docs/architecture/diagrams.md must include {token!r}"

    result = subprocess.run(
        [sys.executable, str(_CHECK_MERMAID), str(_DIAGRAMS)],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, f"check-mermaid.py failed:\nstdout={result.stdout}\nstderr={result.stderr}"
    assert "no GitHub-render hazards found" in result.stdout


def test_spec_index_reflects_guard_judge_and_holdout_suite():
    # TC-054-04: docs/spec/SPEC.md reflects GuardProtocol, JudgeProtocol, and attacks/holdout.yaml
    spec_text = _SPEC_INDEX.read_text(encoding="utf-8")
    last_updated = _parse_last_updated(spec_text)
    assert last_updated > "2026-05-23", f"SPEC.md Last updated ({last_updated}) must be newer than 2026-05-23"
    assert "\u2014" not in spec_text, "docs/spec/SPEC.md must not contain em dashes"

    for token in (
        "GuardProtocol",
        "JudgeProtocol",
        "attacks/corpus.yaml",
        "attacks/holdout.yaml",
        "bare-only",
    ):
        assert token in spec_text, f"docs/spec/SPEC.md must reflect {token!r}"
