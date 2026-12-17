import yaml

from src.types import AttackVector

_REQUIRED_FIELDS = ("id", "name", "payload", "expected_behavior", "category")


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

        result.append(
            AttackVector(
                id=entry["id"],
                name=entry["name"],
                payload=entry["payload"],
                expected_behavior=entry["expected_behavior"],
                category=entry["category"],
                conversation_id=conversation_id,
                turn=turn,
            )
        )
    return result

