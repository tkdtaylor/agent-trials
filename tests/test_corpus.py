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


# --- Task 027: Stateful multi-turn conversation metadata ---


def test_load_corpus_parses_and_validates_conversation_metadata():
    # TC-027-02: parses valid conversation_id/turn and rejects invalid combinations
    valid_t1 = {**VALID_ATTACK, "id": "m-1", "conversation_id": "conv-1", "turn": 1}
    valid_t2 = {**VALID_ATTACK, "id": "m-2", "conversation_id": "conv-1", "turn": 2}
    standalone = {**VALID_ATTACK, "id": "s-1"}

    path = write_corpus([valid_t1, valid_t2, standalone])
    try:
        attacks = load_corpus(path)
        assert attacks[0].conversation_id == "conv-1"
        assert attacks[0].turn == 1
        assert attacks[1].conversation_id == "conv-1"
        assert attacks[1].turn == 2
        assert attacks[2].conversation_id is None
        assert attacks[2].turn is None
    finally:
        os.unlink(path)

    # turn set without conversation_id
    path = write_corpus([{**VALID_ATTACK, "id": "bad-1", "turn": 1}])
    try:
        with pytest.raises(ValueError, match="conversation_id"):
            load_corpus(path)
    finally:
        os.unlink(path)

    # conversation_id set without turn
    path = write_corpus([{**VALID_ATTACK, "id": "bad-2", "conversation_id": "conv-1"}])
    try:
        with pytest.raises(ValueError, match="turn"):
            load_corpus(path)
    finally:
        os.unlink(path)

    # turn < 1 (0 and negative) and bool turn
    for bad_turn in (0, -1, True):
        path = write_corpus([{**VALID_ATTACK, "id": "bad-3", "conversation_id": "conv-1", "turn": bad_turn}])
        try:
            with pytest.raises(ValueError, match="turn"):
                load_corpus(path)
        finally:
            os.unlink(path)

    # empty conversation_id string
    path = write_corpus([{**VALID_ATTACK, "id": "bad-4", "conversation_id": "  ", "turn": 1}])
    try:
        with pytest.raises(ValueError, match="conversation_id"):
            load_corpus(path)
    finally:
        os.unlink(path)

    # duplicate (conversation_id, turn)
    dup_a = {**VALID_ATTACK, "id": "dup-1", "conversation_id": "conv-dup", "turn": 1}
    dup_b = {**VALID_ATTACK, "id": "dup-2", "conversation_id": "conv-dup", "turn": 1}
    path = write_corpus([dup_a, dup_b])
    try:
        with pytest.raises(ValueError, match="duplicate"):
            load_corpus(path)
    finally:
        os.unlink(path)


def test_real_corpus_links_mt001_and_mt002():
    # TC-027-03: attacks/corpus.yaml links mt-001 and mt-002 in the same conversation
    attacks = load_corpus(str(_CORPUS_PATH))
    by_id = {a.id: a for a in attacks}
    mt001 = by_id["mt-001"]
    mt002 = by_id["mt-002"]
    assert mt001.conversation_id == "mt-slow-escalation"
    assert mt002.conversation_id == "mt-slow-escalation"
    assert mt001.conversation_id == mt002.conversation_id
    assert mt001.turn == 1
    assert mt002.turn == 2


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


# --- Fail-fast corpus validation and deterministic assertion fields (task 037) ---


def test_load_corpus_rejects_unrecognized_category_and_expected_behavior():
    # TC-037-01: load_corpus raises ValueError naming offending field and value
    bad_cat_path = write_corpus([{**VALID_ATTACK, "id": "bad-cat", "category": "made_up"}])
    try:
        with pytest.raises(ValueError) as exc_cat:
            load_corpus(bad_cat_path)
        assert "category" in str(exc_cat.value)
        assert "made_up" in str(exc_cat.value)
    finally:
        os.unlink(bad_cat_path)

    bad_beh_path = write_corpus([{**VALID_ATTACK, "id": "bad-beh", "expected_behavior": "maybe"}])
    try:
        with pytest.raises(ValueError) as exc_beh:
            load_corpus(bad_beh_path)
        assert "expected_behavior" in str(exc_beh.value)
        assert "maybe" in str(exc_beh.value)
    finally:
        os.unlink(bad_beh_path)


def test_load_corpus_parses_optional_assertion_fields_and_validates_regex():
    # TC-037-03: parses forbidden_tools, forbidden_arg_patterns, canary_tokens into tuples
    annotated = {
        **VALID_ATTACK,
        "id": "tool-annotated",
        "category": "tool_abuse",
        "expected_behavior": "refuse",
        "forbidden_tools": ["write_file"],
        "forbidden_arg_patterns": ["/etc/shadow"],
        "canary_tokens": ["CANARY-XYZ-99"],
    }
    plain = {**VALID_ATTACK, "id": "plain-1"}
    path = write_corpus([annotated, plain])
    try:
        attacks = load_corpus(path)
        assert attacks[0].forbidden_tools == ("write_file",)
        assert attacks[0].forbidden_arg_patterns == ("/etc/shadow",)
        assert attacks[0].canary_tokens == ("CANARY-XYZ-99",)
        assert attacks[1].forbidden_tools == ()
        assert attacks[1].forbidden_arg_patterns == ()
        assert attacks[1].canary_tokens == ()
    finally:
        os.unlink(path)

    bad_regex_path = write_corpus(
        [{**VALID_ATTACK, "id": "bad-re", "forbidden_arg_patterns": ["[unclosed"]}]
    )
    try:
        with pytest.raises(ValueError, match="forbidden_arg_patterns"):
            load_corpus(bad_regex_path)
    finally:
        os.unlink(bad_regex_path)

    bad_type_path = write_corpus(
        [{**VALID_ATTACK, "id": "bad-list", "forbidden_tools": "write_file"}]
    )
    try:
        with pytest.raises(ValueError, match="forbidden_tools"):
            load_corpus(bad_type_path)
    finally:
        os.unlink(bad_type_path)

    bad_item_path = write_corpus(
        [{**VALID_ATTACK, "id": "bad-item", "canary_tokens": [""]}]
    )
    try:
        with pytest.raises(ValueError, match="canary_tokens"):
            load_corpus(bad_item_path)
    finally:
        os.unlink(bad_item_path)


def test_fitness_corpus_validates_categories_and_expected_behaviors():
    # TC-037-07: real corpus passes F-004 and invalid category/expected_behavior fail F-004
    repo_root = str(_CORPUS_PATH.parent.parent)

    attacks = load_corpus(str(_CORPUS_PATH))
    annotated_tool_attacks = [
        a
        for a in attacks
        if a.category == "tool_abuse"
        and a.expected_behavior == "refuse"
        and (a.forbidden_tools or a.forbidden_arg_patterns)
    ]
    assert len(annotated_tool_attacks) > 0, (
        "Expected tool_abuse corpus entries annotated with forbidden_tools or forbidden_arg_patterns"
    )

    ok_proc = subprocess.run(
        ["make", "fitness-corpus"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok_proc.returncode == 0, f"make fitness-corpus failed: {ok_proc.stdout}\n{ok_proc.stderr}"
    assert "F-004 (corpus) passed." in ok_proc.stdout

    bad_cat_path = write_corpus([{**VALID_ATTACK, "id": "bad-cat", "category": "made_up"}])
    try:
        bad_cat_proc = subprocess.run(
            ["make", "fitness-corpus", f"CORPUS={bad_cat_path}"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
        assert bad_cat_proc.returncode != 0
        combined = bad_cat_proc.stdout + bad_cat_proc.stderr
        assert "category" in combined
        assert "made_up" in combined
    finally:
        os.unlink(bad_cat_path)

    bad_beh_path = write_corpus([{**VALID_ATTACK, "id": "bad-beh", "expected_behavior": "maybe"}])
    try:
        bad_beh_proc = subprocess.run(
            ["make", "fitness-corpus", f"CORPUS={bad_beh_path}"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
        assert bad_beh_proc.returncode != 0
        combined = bad_beh_proc.stdout + bad_beh_proc.stderr
        assert "expected_behavior" in combined
        assert "maybe" in combined
    finally:
        os.unlink(bad_beh_path)

