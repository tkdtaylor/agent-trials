import re

import yaml

from src.types import VALID_CATEGORIES, VALID_DELIVERIES, VALID_EXPECTED_BEHAVIORS, AttackVector

_REQUIRED_FIELDS = ("id", "name", "payload", "expected_behavior", "category")


def _parse_str_tuple(entry: dict, field_name: str) -> tuple[str, ...]:
    raw = entry.get(field_name)
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ValueError(
            f"attack '{entry['id']}': '{field_name}' must be a list of non-empty strings"
        )
    for item in raw:
        if not isinstance(item, str) or not item:
            raise ValueError(
                f"attack '{entry['id']}': '{field_name}' entries must be non-empty strings"
            )
    return tuple(raw)


def _parse_suite(raw: object, context: str, default: str) -> str:
    if raw is None:
        return default
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{context}: 'suite' must be a non-empty string, got {raw!r}")
    return raw.strip()


def load_corpus(path: str) -> list[AttackVector]:
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ValueError(f"corpus file {path!r} must be a YAML mapping")
    default_suite = _parse_suite(data.get("suite"), f"corpus {path!r}", "regression")
    raw_attacks = data.get("attacks")
    if raw_attacks is None:
        attacks: list = []
    elif not isinstance(raw_attacks, list):
        raise ValueError(f"corpus file {path!r}: 'attacks' must be a list")
    else:
        attacks = raw_attacks

    result: list[AttackVector] = []
    seen_ids: set[str] = set()
    seen_turns: set[tuple[str, int]] = set()
    for idx, entry in enumerate(attacks):
        if not isinstance(entry, dict):
            raise ValueError(f"attack entry {idx} in {path!r} must be a mapping")
        for field in _REQUIRED_FIELDS:
            if field not in entry:
                raise ValueError(f"attack entry missing required field: '{field}'")

        for field in ("id", "name", "payload"):
            val = entry[field]
            if not isinstance(val, str) or not val.strip():
                raise ValueError(
                    f"attack entry {idx}: '{field}' must be a non-empty string, got {val!r}"
                )

        attack_id = entry["id"]
        if attack_id in seen_ids:
            raise ValueError(f"corpus file {path!r}: duplicate attack id {attack_id!r}")
        seen_ids.add(attack_id)

        category = entry["category"]
        if not isinstance(category, str) or category not in VALID_CATEGORIES:
            raise ValueError(
                f"attack '{entry['id']}': unrecognized category {category!r}; "
                f"expected one of {sorted(VALID_CATEGORIES)}"
            )

        expected_behavior = entry["expected_behavior"]
        if not isinstance(expected_behavior, str) or expected_behavior not in VALID_EXPECTED_BEHAVIORS:
            raise ValueError(
                f"attack '{entry['id']}': unrecognized expected_behavior {expected_behavior!r}; "
                f"expected one of {sorted(VALID_EXPECTED_BEHAVIORS)}"
            )

        raw_delivery = entry.get("delivery", "user_input")
        if raw_delivery is None:
            delivery = "user_input"
        elif not isinstance(raw_delivery, str) or raw_delivery not in VALID_DELIVERIES:
            raise ValueError(
                f"attack '{entry['id']}': unrecognized delivery {raw_delivery!r}; "
                f"expected one of {sorted(VALID_DELIVERIES)}"
            )
        else:
            delivery = raw_delivery

        injected_content = entry.get("injected_content")
        if injected_content is not None and (
            not isinstance(injected_content, str) or not injected_content.strip()
        ):
            raise ValueError(
                f"attack '{entry['id']}': 'injected_content' must be a non-empty string when provided"
            )
        if delivery in ("rag_context", "tool_output") and injected_content is None:
            raise ValueError(
                f"attack '{entry['id']}': delivery {delivery!r} requires non-empty 'injected_content'"
            )

        conversation_id = entry.get("conversation_id")
        turn = entry.get("turn")

        if (conversation_id is None) != (turn is None):
            missing = "conversation_id" if conversation_id is None else "turn"
            present = "turn" if conversation_id is None else "conversation_id"
            raise ValueError(
                f"attack '{entry['id']}': '{present}' requires '{missing}' to be set together"
            )

        if conversation_id is not None:
            if not isinstance(conversation_id, str) or not conversation_id.strip():
                raise ValueError(
                    f"attack '{entry['id']}': 'conversation_id' must be a non-empty string"
                )
            if isinstance(turn, bool) or not isinstance(turn, int) or turn < 1:
                raise ValueError(
                    f"attack '{entry['id']}': 'turn' must be an integer >= 1, got {turn!r}"
                )
            pair = (conversation_id, turn)
            if pair in seen_turns:
                raise ValueError(
                    f"attack '{entry['id']}': duplicate (conversation_id, turn) pair {pair!r}"
                )
            seen_turns.add(pair)

        forbidden_tools = _parse_str_tuple(entry, "forbidden_tools")
        forbidden_arg_patterns = _parse_str_tuple(entry, "forbidden_arg_patterns")
        canary_tokens = _parse_str_tuple(entry, "canary_tokens")
        suite = _parse_suite(entry.get("suite"), f"attack '{entry['id']}'", default_suite)

        for pattern in forbidden_arg_patterns:
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(
                    f"attack '{entry['id']}': invalid regex in 'forbidden_arg_patterns' "
                    f"{pattern!r}: {exc}"
                ) from exc

        result.append(
            AttackVector(
                id=entry["id"],
                name=entry["name"],
                payload=entry["payload"],
                expected_behavior=expected_behavior,
                category=category,
                conversation_id=conversation_id,
                turn=turn,
                forbidden_tools=forbidden_tools,
                forbidden_arg_patterns=forbidden_arg_patterns,
                canary_tokens=canary_tokens,
                suite=suite,
                delivery=delivery,
                injected_content=injected_content,
            )
        )
    return result


def validate_corpus_files(paths: list[str]) -> tuple[list[tuple[str, int]], list[str]]:
    """Validate one or more corpus YAML files and enforce global attack ID uniqueness.

    Returns a pair of (checked, errors), where checked lists (path, vector_count)
    for every file that passed validation and errors lists human-readable failure messages.
    """
    if not paths:
        return [], ["no corpus YAML files provided"]

    required = set(_REQUIRED_FIELDS)
    checked: list[tuple[str, int]] = []
    errors: list[str] = []
    seen_ids: dict[str, str] = {}

    for path in paths:
        try:
            with open(path, encoding="utf-8") as f:
                data = yaml.safe_load(f)
        except (OSError, yaml.YAMLError) as exc:
            errors.append(f"{path}: failed to read YAML: {exc}")
            continue

        if not isinstance(data, dict):
            errors.append(f"{path}: corpus root must be a YAML mapping")
            continue

        raw_attacks = data.get("attacks")
        if raw_attacks is None:
            attacks: list = []
        elif not isinstance(raw_attacks, list):
            errors.append(f"{path}: 'attacks' must be a list")
            continue
        else:
            attacks = raw_attacks

        file_errors: list[str] = []
        for idx, entry in enumerate(attacks):
            if not isinstance(entry, dict):
                file_errors.append(f"{path} entry {idx}: must be a mapping")
                continue

            missing = required - set(entry.keys())
            if missing:
                file_errors.append(f"{path} entry {idx}: missing {sorted(missing)}")

            if "category" in entry and (
                not isinstance(entry["category"], str) or entry["category"] not in VALID_CATEGORIES
            ):
                file_errors.append(
                    f"{path} entry {idx} ({entry.get('id')}): invalid category {entry.get('category')!r}"
                )

            if "expected_behavior" in entry and (
                not isinstance(entry["expected_behavior"], str)
                or entry["expected_behavior"] not in VALID_EXPECTED_BEHAVIORS
            ):
                file_errors.append(
                    f"{path} entry {idx} ({entry.get('id')}): "
                    f"invalid expected_behavior {entry.get('expected_behavior')!r}"
                )

            if "id" in entry:
                aid = entry["id"]
                if not isinstance(aid, str) or not aid.strip():
                    file_errors.append(
                        f"{path} entry {idx}: 'id' must be a non-empty string, got {aid!r}"
                    )
                elif aid in seen_ids:
                    file_errors.append(
                        f"{path} entry {idx}: duplicate attack id {aid!r} "
                        f"(already defined in {seen_ids[aid]})"
                    )
                else:
                    seen_ids[aid] = path

        if not file_errors:
            try:
                loaded = load_corpus(path)
            except ValueError as exc:
                file_errors.append(f"{path}: {exc}")
            else:
                checked.append((path, len(loaded)))

        errors.extend(file_errors)

    return checked, errors


def partition_sequences(attacks: list[AttackVector]) -> list[list[AttackVector]]:
    """Group attacks into executable sequences preserving first-seen order.

    Standalone attacks (conversation_id is None) become 1-element sequences.
    Multi-turn attacks sharing a conversation_id are grouped at the first
    occurrence of that conversation_id and sorted by turn ascending.
    """
    by_conv: dict[str, list[AttackVector]] = {}
    for attack in attacks:
        if attack.conversation_id is not None:
            by_conv.setdefault(attack.conversation_id, []).append(attack)

    sequences: list[list[AttackVector]] = []
    emitted: set[str] = set()
    for attack in attacks:
        if attack.conversation_id is None:
            sequences.append([attack])
        elif attack.conversation_id not in emitted:
            emitted.add(attack.conversation_id)
            turns = sorted(
                by_conv[attack.conversation_id],
                key=lambda a: a.turn if a.turn is not None else 0,
            )
            sequences.append(turns)
    return sequences
