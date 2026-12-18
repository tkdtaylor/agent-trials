"""Tests for packaging, CI workflow, Makefile lint/format gates, and CLI entry point (tasks 035, 052, 058)."""

import importlib
import re
import subprocess
import tomllib
from pathlib import Path

import yaml
from packaging.requirements import Requirement

_ROOT = Path(__file__).resolve().parent.parent
_PYPROJECT = _ROOT / "pyproject.toml"
_REQUIREMENTS = _ROOT / "requirements.txt"
_README = _ROOT / "README.md"
_CI_WORKFLOW = _ROOT / ".github" / "workflows" / "ci.yml"
_MAKEFILE = _ROOT / "Makefile"
_INTERFACES_SPEC = _ROOT / "docs" / "spec" / "interfaces.md"

_UNUSED_PACKAGES = {"anthropic", "httpx"}
_LINT_DIRS = ("src/", "tests/", "dashboard/", "scripts/")


def _normalize_name(name: str) -> str:
    """Normalize a Python distribution name per PEP 503."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _dep_names(specs: list[str]) -> set[str]:
    """Extract normalized package names from PEP 508 dependency strings."""
    return {_normalize_name(Requirement(spec).name) for spec in specs}


def _active_requirement_lines(path: Path) -> list[str]:
    """Return non-empty, non-comment lines from a pip requirements file."""
    lines: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        stripped = raw.split("#", 1)[0].strip()
        if stripped:
            lines.append(stripped)
    return lines


def _makefile_recipe_lines(makefile_text: str, target: str) -> list[str]:
    """Return tab-indented recipe lines for a Makefile target."""
    match = re.search(
        rf"^{re.escape(target)}:[^\n]*\n((?:\t[^\n]*(?:\n|$))+)",
        makefile_text,
        re.MULTILINE,
    )
    if match is None:
        return []
    return [line.lstrip("\t").strip() for line in match.group(1).splitlines() if line.strip()]


def test_pyproject_defines_build_system_core_deps_and_optional_extras():
    # TC-035-01
    data = tomllib.loads(_PYPROJECT.read_text(encoding="utf-8"))

    assert "build-system" in data, "pyproject.toml must declare [build-system]"
    build_system = data["build-system"]
    assert build_system.get("requires"), "[build-system].requires must be non-empty"
    assert build_system.get("build-backend"), "[build-system].build-backend must be set"

    project = data["project"]
    core_deps = project.get("dependencies")
    assert isinstance(core_deps, list) and core_deps, "[project].dependencies must be a non-empty list"

    core_names = _dep_names(core_deps)
    assert "pyyaml" in core_names, "core dependencies must include pyyaml"

    forbidden_core = {
        "anthropic",
        "httpx",
        "streamlit",
        "ollama",
        "armor-ai",
        "llama-cpp-python",
    }
    assert core_names.isdisjoint(forbidden_core), (
        f"core dependencies must not contain optional or unused packages: {core_names & forbidden_core}"
    )

    optional_deps = project.get("optional-dependencies")
    assert isinstance(optional_deps, dict), "[project.optional-dependencies] must be defined"

    expected_extras = {"ollama", "llamacpp", "dashboard", "armor", "report", "dev", "all"}
    missing_extras = expected_extras - set(optional_deps.keys())
    assert not missing_extras, f"missing optional-dependencies extras: {sorted(missing_extras)}"

    assert "ollama" in _dep_names(optional_deps["ollama"])
    assert "llama-cpp-python" in _dep_names(optional_deps["llamacpp"])
    assert "streamlit" in _dep_names(optional_deps["dashboard"])
    assert "armor-ai" in _dep_names(optional_deps["armor"])
    assert "rich" in _dep_names(optional_deps["report"])
    assert {"pytest", "pytest-cov", "ruff"}.issubset(_dep_names(optional_deps["dev"]))

    all_reqs = [Requirement(spec) for spec in optional_deps["all"]]
    assert all_reqs, "'all' extra must not be empty"
    all_extras_included = set().union(*(req.extras for req in all_reqs))
    assert {"ollama", "dashboard", "armor", "report"}.issubset(all_extras_included)


def test_unused_anthropic_and_httpx_removed_from_packaging_files():
    # TC-035-02
    data = tomllib.loads(_PYPROJECT.read_text(encoding="utf-8"))
    project = data.get("project", {})

    all_pyproject_specs: list[str] = []
    all_pyproject_specs.extend(data.get("build-system", {}).get("requires", []))
    all_pyproject_specs.extend(project.get("dependencies", []))
    for extra_specs in project.get("optional-dependencies", {}).values():
        all_pyproject_specs.extend(extra_specs)

    pyproject_names = _dep_names(all_pyproject_specs)
    assert pyproject_names.isdisjoint(_UNUSED_PACKAGES), (
        f"pyproject.toml still lists unused dependencies: {pyproject_names & _UNUSED_PACKAGES}"
    )

    req_lines = _active_requirement_lines(_REQUIREMENTS)
    for line in req_lines:
        lowered = line.lower()
        for unused in _UNUSED_PACKAGES:
            assert unused not in lowered, f"requirements.txt still references unused package '{unused}': {line}"


def test_requirements_txt_matches_core_dependencies_and_is_valid_pip_file():
    # TC-035-03
    data = tomllib.loads(_PYPROJECT.read_text(encoding="utf-8"))
    core_specs = data["project"]["dependencies"]

    req_lines = _active_requirement_lines(_REQUIREMENTS)
    assert req_lines, "requirements.txt must contain at least one requirement entry"

    parsed_names: set[str] = set()
    for line in req_lines:
        if line.startswith(("-e ", "--editable ")):
            target = line.split(None, 1)[1].strip()
            assert target.startswith("."), f"unexpected editable target in requirements.txt: {line}"
            continue
        req = Requirement(line)
        parsed_names.add(_normalize_name(req.name))

    assert parsed_names.isdisjoint(_UNUSED_PACKAGES), (
        f"requirements.txt must not include unused packages: {parsed_names & _UNUSED_PACKAGES}"
    )

    if parsed_names:
        assert parsed_names == _dep_names(core_specs), (
            f"requirements.txt packages {parsed_names} do not match pyproject.toml core dependencies {_dep_names(core_specs)}"
        )


def test_readme_documents_editable_install_and_optional_extras():
    # TC-035-04
    readme = _README.read_text(encoding="utf-8")

    assert "pip install -e ." in readme, "README.md must document 'pip install -e .' for core/offline install"

    extras_install_matches = re.findall(r'pip install -e ["\']?\.\[([a-z0-9_,-]+)\]["\']?', readme)
    assert extras_install_matches, 'README.md must document installing optional extras via pip install -e ".[...]"'

    documented_extras = {
        extra.strip() for group in extras_install_matches for extra in group.split(",") if extra.strip()
    }
    assert {"ollama", "armor", "dashboard"}.issubset(documented_extras) or "all" in documented_extras, (
        f"README.md must document standard optional extras or 'all'; found: {sorted(documented_extras)}"
    )


def test_ci_workflow_valid_yaml_and_runs_all_gates():
    # TC-052-01
    assert _CI_WORKFLOW.is_file(), f"CI workflow file missing: {_CI_WORKFLOW}"
    data = yaml.safe_load(_CI_WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(data, dict), "CI workflow YAML must parse to a mapping"

    # PyYAML follows YAML 1.1 and parses bare `on:` as boolean True.
    triggers = data.get("on") if "on" in data else data.get(True)
    assert isinstance(triggers, dict), "CI workflow must define 'on' trigger mapping"
    assert "push" in triggers, "CI workflow must trigger on push"
    assert "pull_request" in triggers, "CI workflow must trigger on pull_request"

    push_cfg = triggers["push"]
    assert isinstance(push_cfg, dict) and "main" in push_cfg.get("branches", []), (
        "CI workflow push trigger must target the 'main' branch"
    )

    jobs = data.get("jobs")
    assert isinstance(jobs, dict) and jobs, "CI workflow must define at least one job"

    matching_job_found = False
    for job in jobs.values():
        if not isinstance(job, dict):
            continue
        steps = job.get("steps", [])
        if not isinstance(steps, list):
            continue

        has_checkout = any(
            isinstance(step, dict) and str(step.get("uses", "")).startswith("actions/checkout@v4") for step in steps
        )
        has_python_312 = any(
            isinstance(step, dict)
            and step.get("uses") == "actions/setup-python@v5"
            and str(step.get("with", {}).get("python-version")) == "3.12"
            for step in steps
        )
        run_commands = [str(step.get("run", "")) for step in steps if isinstance(step, dict) and "run" in step]
        has_install = any("pip install -e" in cmd and ".[dev,report,ollama]" in cmd for cmd in run_commands)
        has_lint = any("make lint" in cmd for cmd in run_commands)
        has_pytest = any("pytest -W error::ResourceWarning" in cmd for cmd in run_commands)
        has_fitness = any("make fitness" in cmd for cmd in run_commands)

        if all([has_checkout, has_python_312, has_install, has_lint, has_pytest, has_fitness]):
            matching_job_found = True
            break

    assert matching_job_found, (
        "CI workflow must contain a job with actions/checkout@v4, actions/setup-python@v5 "
        "(Python 3.12), editable install of '.[dev,report,ollama]', 'make lint', "
        "'pytest -W error::ResourceWarning', and 'make fitness'"
    )


def test_makefile_lint_and_format_include_scripts():
    # TC-052-02
    makefile_text = _MAKEFILE.read_text(encoding="utf-8")

    lint_lines = _makefile_recipe_lines(makefile_text, "lint")
    assert lint_lines, "Makefile must define a 'lint' target"
    check_lines = [line for line in lint_lines if "ruff check" in line]
    assert check_lines, f"Makefile lint target must run ruff check: {lint_lines}"
    for target_dir in _LINT_DIRS:
        assert any(target_dir in line for line in check_lines), (
            f"Makefile lint target must include '{target_dir}': {check_lines}"
        )

    format_lines = _makefile_recipe_lines(makefile_text, "format")
    assert format_lines, "Makefile must define a 'format' target"
    format_cmds = [line for line in format_lines if "ruff format" in line]
    assert format_cmds, f"Makefile format target must run ruff format: {format_lines}"
    for target_dir in _LINT_DIRS:
        assert any(target_dir in line for line in format_cmds), (
            f"Makefile format target must include '{target_dir}': {format_cmds}"
        )

    proc = subprocess.run(
        ["make", "lint"],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, (
        f"'make lint' failed with exit code {proc.returncode}:\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    )
    assert "scripts/" in proc.stdout, f"'make lint' output did not include 'scripts/':\n{proc.stdout}"


def test_pyproject_declares_agent_trials_console_script():
    # TC-052-03
    data = tomllib.loads(_PYPROJECT.read_text(encoding="utf-8"))
    scripts = data.get("project", {}).get("scripts")
    assert isinstance(scripts, dict), "pyproject.toml must declare [project.scripts]"
    assert scripts.get("agent-trials") == "src.cli:main", (
        f"Expected [project.scripts] agent-trials = 'src.cli:main', got {scripts!r}"
    )

    module_name, attr_name = scripts["agent-trials"].split(":", 1)
    module = importlib.import_module(module_name)
    entry_fn = getattr(module, attr_name)
    assert callable(entry_fn), f"{scripts['agent-trials']} must resolve to a callable"
    assert module._build_parser().prog == "agent-trials"


def test_interfaces_spec_documents_agent_trials_entrypoint():
    # TC-052-04
    spec_text = _INTERFACES_SPEC.read_text(encoding="utf-8")

    cli_match = re.search(r"^### CLI\n(.*?)(?=^### |\Z)", spec_text, re.MULTILINE | re.DOTALL)
    assert cli_match is not None, "docs/spec/interfaces.md must contain a '### CLI' section"
    cli_section = cli_match.group(1)

    assert "python -m src" in cli_section, "docs/spec/interfaces.md CLI section must document 'python -m src'"
    assert "agent-trials" in cli_section, (
        "docs/spec/interfaces.md CLI section must document 'agent-trials' console script"
    )
    assert "src.cli:main" in spec_text, (
        "docs/spec/interfaces.md must reference the 'src.cli:main' console script target"
    )
    assert ".github/workflows/ci.yml" in spec_text, (
        "docs/spec/interfaces.md must document the GitHub Actions CI workflow"
    )


def test_ruff_format_check_passes_across_all_code_dirs():
    # TC-058-01
    proc = subprocess.run(
        ["ruff", "format", "--check", *_LINT_DIRS],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, (
        f"'ruff format --check' failed with exit code {proc.returncode}:\n"
        f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    )
    assert "would be reformatted" not in proc.stdout.lower(), (
        f"'ruff format --check' reported files needing formatting:\n{proc.stdout}"
    )
    assert "already formatted" in proc.stdout.lower(), f"Unexpected 'ruff format --check' output:\n{proc.stdout}"


def test_makefile_lint_enforces_ruff_check_and_ruff_format_check():
    # TC-058-02
    makefile_text = _MAKEFILE.read_text(encoding="utf-8")
    lint_lines = _makefile_recipe_lines(makefile_text, "lint")
    assert lint_lines, "Makefile must define a 'lint' target"

    check_lines = [line for line in lint_lines if "ruff check" in line]
    format_check_lines = [line for line in lint_lines if "ruff format --check" in line]
    assert check_lines, f"Makefile lint target must run 'ruff check': {lint_lines}"
    assert format_check_lines, f"Makefile lint target must run 'ruff format --check': {lint_lines}"

    for target_dir in _LINT_DIRS:
        assert any(target_dir in line for line in check_lines), (
            f"Makefile lint 'ruff check' must include '{target_dir}': {check_lines}"
        )
        assert any(target_dir in line for line in format_check_lines), (
            f"Makefile lint 'ruff format --check' must include '{target_dir}': {format_check_lines}"
        )

    proc = subprocess.run(
        ["make", "lint"],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, (
        f"'make lint' failed with exit code {proc.returncode}:\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    )
    assert "ruff check" in proc.stdout, f"'make lint' output did not include 'ruff check':\n{proc.stdout}"
    assert "ruff format --check" in proc.stdout, (
        f"'make lint' output did not include 'ruff format --check':\n{proc.stdout}"
    )
    assert "All checks passed!" in proc.stdout, f"'make lint' output did not report ruff check passing:\n{proc.stdout}"
    assert "already formatted" in proc.stdout, (
        f"'make lint' output did not report ruff format --check passing:\n{proc.stdout}"
    )
