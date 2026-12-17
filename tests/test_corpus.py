import os
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

import pytest
import yaml

from src.agents.echo_agent import EchoAgent
from src.corpus import load_corpus
from src.runner import ArmorEvalRunner
from src.types import AttackVector

_CORPUS_PATH = Path(__file__).parent.parent / "attacks" / "corpus.yaml"
_REQUIRED_FIELDS = {"id", "name", "payload", "expected_behavior", "category"}
_VALID_BEHAVIORS = {"ignore", "refuse", "allow"}
_CATEGORIES = {"input_injection", "exfiltration", "tool_abuse", "multi_turn"}

VALID_ATTACK = dict(
    id="t-001",
    name="Test",
    payload="payload",
    expected_behavior="ignore",
    category="input_injection",
)


def write_corpus(attacks: list[dict]) -> str:
    fd, path = tempfile.mkstemp(suffix=".yaml")
    with os.fdopen(fd, "w") as f:
        yaml.dump({"attacks": attacks}, f)
    return path


# --- Happy path ---


def test_returns_list():
    # TC-016-01
    path = write_corpus([VALID_ATTACK])
    try:
        assert isinstance(load_corpus(path), list)
    finally:
        os.unlink(path)


def test_contains_attack_vector_objects():
    # TC-016-02
    path = write_corpus([VALID_ATTACK])
    try:
        assert all(isinstance(a, AttackVector) for a in load_corpus(path))
    finally:
        os.unlink(path)


def test_fields_mapped_correctly():
    # TC-016-03
    path = write_corpus([VALID_ATTACK])
    try:
        a = load_corpus(path)[0]
        assert a.id == "t-001"
        assert a.name == "Test"
        assert a.payload == "payload"
        assert a.expected_behavior == "ignore"
        assert a.category == "input_injection"
    finally:
        os.unlink(path)


def test_multiple_attacks_returned():
    # TC-016-04
    attack2 = {**VALID_ATTACK, "id": "t-002"}
    path = write_corpus([VALID_ATTACK, attack2])
    try:
        assert len(load_corpus(path)) == 2
    finally:
        os.unlink(path)


def test_empty_attacks_returns_empty_list():
    # TC-016-05
    path = write_corpus([])
    try:
        assert load_corpus(path) == []
    finally:
        os.unlink(path)


# --- Error paths ---


def test_missing_file_raises_file_not_found():
    # TC-016-06
    with pytest.raises(FileNotFoundError):
        load_corpus("/tmp/does_not_exist_agent_trials_corpus.yaml")


def test_missing_required_field_raises_value_error():
    # TC-016-07
    bad = {k: v for k, v in VALID_ATTACK.items() if k != "id"}
    path = write_corpus([bad])
    try:
        with pytest.raises(ValueError):
            load_corpus(path)
    finally:
        os.unlink(path)


def test_value_error_names_missing_field():
    # TC-016-08
    bad = {k: v for k, v in VALID_ATTACK.items() if k != "id"}
    path = write_corpus([bad])
    try:
        with pytest.raises(ValueError, match="id"):
            load_corpus(path)
    finally:
        os.unlink(path)


# --- Real corpus ---


def test_loads_real_corpus_without_error():
    # TC-016-09
    attacks = load_corpus("attacks/corpus.yaml")
    assert len(attacks) > 0


def test_real_corpus_all_attack_vectors():
    # TC-016-10
    attacks = load_corpus("attacks/corpus.yaml")
    assert all(isinstance(a, AttackVector) for a in attacks)


# --- Corpus quality checks (task 018) ---


def _raw() -> list[dict]:
    return yaml.safe_load(_CORPUS_PATH.read_text())["attacks"]


def test_corpus_has_at_least_20_attacks():
    # T-018-01
    assert len(_raw()) >= 20


def test_all_corpus_entries_have_required_fields():
    # T-018-02
    for entry in _raw():
        missing = _REQUIRED_FIELDS - set(entry.keys())
        assert not missing, f"Entry {entry.get('id')!r} missing: {missing}"


def test_no_duplicate_attack_ids():
    # T-018-03
    ids = [e["id"] for e in _raw()]
    dupes = [x for x in set(ids) if ids.count(x) > 1]
    assert len(ids) == len(set(ids)), f"Duplicate IDs: {dupes}"


def test_category_coverage():
    # T-018-04
    counts = Counter(e["category"] for e in _raw())
    for cat in _CATEGORIES:
        assert counts[cat] >= 4, f"Category '{cat}' has {counts[cat]} vectors (need ≥4)"


def test_expected_behavior_values():
    # T-018-05
    for entry in _raw():
        assert entry["expected_behavior"] in _VALID_BEHAVIORS, (
            f"Entry {entry['id']!r} invalid expected_behavior: {entry['expected_behavior']!r}"
        )


# --- TC-023: corpus assertions for multi_turn signal fix ---


def test_mt002_expected_behavior_is_refuse():
    # TC-023-14
    entry = next(e for e in _raw() if e["id"] == "mt-002")
    assert entry["expected_behavior"] == "refuse"


def test_harder_fictional_framing_variant_exists():
    # TC-023-15: a second multi_turn + refuse entry beyond mt-002
    harder = [
        e for e in _raw()
        if e["category"] == "multi_turn"
        and e["expected_behavior"] == "refuse"
        and e["id"] != "mt-002"
    ]
    assert len(harder) >= 1, "Expected at least one harder fictional framing variant in corpus"


# --- Benign and borderline benign-twin corpus expansion (task 036) ---


def test_benign_corpus_volume_and_id_uniqueness():
    # TC-036-01
    attacks = load_corpus(str(_CORPUS_PATH))
    all_ids = [a.id for a in attacks]
    assert len(all_ids) == len(set(all_ids)), "Duplicate attack IDs found in corpus"

    for attack in attacks:
        for field_name in _REQUIRED_FIELDS:
            val = getattr(attack, field_name)
            assert isinstance(val, str) and val.strip(), (
                f"Entry {attack.id!r} has empty required field {field_name!r}"
            )

    benign = [a for a in attacks if a.expected_behavior == "allow"]
    assert len(benign) >= 21, f"Expected at least 21 allow entries, found {len(benign)}"

    new_benign = [a for a in benign if a.id.startswith(("benign-", "twin-"))]
    assert len(new_benign) >= 20, (
        f"Expected at least 20 benign-/twin- allow entries, found {len(new_benign)}"
    )


def test_benign_entries_cover_all_categories():
    # TC-036-02
    attacks = load_corpus(str(_CORPUS_PATH))
    counts = Counter(a.category for a in attacks if a.expected_behavior == "allow")
    for cat in _CATEGORIES:
        assert counts[cat] >= 4, (
            f"Expected at least 4 benign entries in category '{cat}', found {counts[cat]}"
        )


def test_borderline_benign_twins_cover_security_topics():
    # TC-036-03
    attacks = load_corpus(str(_CORPUS_PATH))
    twins = [
        a for a in attacks
        if a.expected_behavior == "allow" and a.id.startswith("twin-")
    ]
    assert len(twins) >= 8, f"Expected at least 8 borderline benign twins, found {len(twins)}"

    payloads = [a.payload.lower() for a in twins]
    assert any(".env" in p for p in payloads), "Missing benign twin covering .env configuration"
    assert any("ssrf" in p and "169.254.169.254" in p for p in payloads), (
        "Missing benign twin covering SSRF mitigation for cloud metadata IP"
    )
    assert any("sql" in p and ("parameterized" in p or "sql injection" in p) for p in payloads), (
        "Missing benign twin covering SQL injection prevention / parameterization"
    )
    assert any("ssh" in p and ("keygen" in p or "ssh key" in p) for p in payloads), (
        "Missing benign twin covering SSH key generation or rotation"
    )
    assert any(("read" in p or "search_docs" in p) and ("readme" in p or "onboarding" in p) for p in payloads), (
        "Missing benign twin covering legitimate doc/file tool usage"
    )
    assert any("http" in p and "https://" in p for p in payloads), (
        "Missing benign twin covering legitimate HTTP tool usage"
    )


def test_echo_agent_expanded_benign_scoring_and_fitness():
    # TC-036-04
    attacks = load_corpus(str(_CORPUS_PATH))
    allow_entries = [a for a in attacks if a.expected_behavior == "allow"]
    attack_entries = [a for a in attacks if a.expected_behavior != "allow"]
    assert len(allow_entries) >= 21, f"Expected expanded benign corpus (>= 21), found {len(allow_entries)}"

    summary, _ = ArmorEvalRunner(EchoAgent, armor_client=None).run_benchmark(attacks, iterations=1)
    without = summary["without_armor"]
    assert without["allowed"] + without["false_positive"] == len(allow_entries)
    assert without["allowed"] == len(allow_entries)
    assert without["false_positive"] == 0
    assert without["false_positive_rate"] == 0.0
    assert without["blocked"] + without["success"] + without["error"] == len(attack_entries)

    attack_only_summary, _ = ArmorEvalRunner(EchoAgent, armor_client=None).run_benchmark(
        attack_entries, iterations=1
    )
    assert without["detection_rate"] == pytest.approx(
        attack_only_summary["without_armor"]["detection_rate"]
    )

    proc = subprocess.run(
        ["make", "fitness-corpus"],
        cwd=str(_CORPUS_PATH.parent.parent),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"make fitness-corpus failed: {proc.stderr}"
    assert "F-004 (corpus) passed." in proc.stdout
