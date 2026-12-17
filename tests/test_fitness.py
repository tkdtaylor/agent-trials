"""Tests for fitness function F-001 and documentation alignment (task 043)."""

import re
import subprocess
from pathlib import Path

import pytest

from src.corpus import load_corpus

_ROOT = Path(__file__).resolve().parent.parent
_MAKEFILE = _ROOT / "Makefile"
_FITNESS_SPEC = _ROOT / "docs" / "spec" / "fitness-functions.md"
_ROADMAP = _ROOT / "docs" / "plans" / "roadmap.md"
_README = _ROOT / "README.md"


def _run_f001(*extra_args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["make", "fitness-no-inline-verdict", *extra_args],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )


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
