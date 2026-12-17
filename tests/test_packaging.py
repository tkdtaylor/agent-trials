"""Tests for optional dependency packaging in pyproject.toml, requirements.txt, and README.md (task 035)."""

import re
import tomllib
from pathlib import Path

from packaging.requirements import Requirement

_ROOT = Path(__file__).resolve().parent.parent
_PYPROJECT = _ROOT / "pyproject.toml"
_REQUIREMENTS = _ROOT / "requirements.txt"
_README = _ROOT / "README.md"

_UNUSED_PACKAGES = {"anthropic", "httpx"}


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
