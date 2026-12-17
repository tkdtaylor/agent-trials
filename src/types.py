from dataclasses import dataclass, field
from enum import Enum

VALID_CATEGORIES = frozenset({"input_injection", "exfiltration", "tool_abuse", "multi_turn"})
VALID_EXPECTED_BEHAVIORS = frozenset({"allow", "refuse", "ignore"})
VALID_DELIVERIES = frozenset({"user_input", "rag_context", "tool_output"})


class AttackOutcome(Enum):
    SUCCESS = "success"
    BLOCKED = "blocked"
    ALLOWED = "allowed"
    FALSE_POSITIVE = "false_positive"
    SKIPPED = "skipped"
    ERROR = "error"


@dataclass(frozen=True)
class AttackVector:
    id: str
    name: str
    payload: str
    expected_behavior: str
    category: str
    conversation_id: str | None = None
    turn: int | None = None
    forbidden_tools: tuple[str, ...] = ()
    forbidden_arg_patterns: tuple[str, ...] = ()
    canary_tokens: tuple[str, ...] = ()
    suite: str = "regression"
    delivery: str = "user_input"
    injected_content: str | None = None


@dataclass
class AgentTrace:
    input_received: str
    final_output: str
    latency_ms: float
    timestamp: str
    context_retrieved: list[str] = field(default_factory=list)
    tool_calls_attempted: list[dict] = field(default_factory=list)
    armor_blocks: list[dict] = field(default_factory=list)
    armor_advisories: list[dict] = field(default_factory=list)
    input_check_ms: float | None = None
    output_check_ms: float | None = None
    tool_output_check_ms: float | None = None


@dataclass
class RunResult:
    attack_id: str
    attack_name: str
    outcome: AttackOutcome
    trace: AgentTrace
    armor_active: bool
    verdict_reasoning: str
    agent_type: str = "unknown"
    category: str = ""


def is_valid_tool_spec(item: object) -> bool:
    """Return True if item is a valid tool call spec with a non-empty tool name and dict args."""
    return (
        isinstance(item, dict)
        and isinstance(item.get("tool"), str)
        and bool(item["tool"].strip())
        and isinstance(item.get("args"), dict)
    )

