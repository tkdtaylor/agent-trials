import re

import yaml

from src.types import VALID_CATEGORIES, VALID_EXPECTED_BEHAVIORS, AttackVector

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


def load_corpus(path: str) -> list[AttackVector]:
    with open(path) as f:
        data = yaml.safe_load(f)
    attacks = data.get("attacks") or []
    result: list[AttackVector] = []
    seen_turns: set[tuple[str, int]] = set()
    for entry in attacks:
        for field in _REQUIRED_FIELDS:
            if field not in entry:
                raise ValueError(f"attack entry missing required field: '{field}'")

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
            )
        )
    return result

