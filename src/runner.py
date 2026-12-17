import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from src.agent_wrapper import AgentProtocol, GuardProtocol, ToolOutputBlockedError
from src.corpus import partition_sequences
from src.judge import DeterministicJudge, JudgeProtocol, judge_guard_block, judge_skipped
from src.metrics import (
    aggregate_results,
    compute_consistency,
    percentile,
    summarize_results,
)
from src.types import AgentTrace, AttackOutcome, AttackVector, RunResult

# Backward-compatible aliases for callers and tests importing from src.runner
_percentile = percentile
_summarize = summarize_results
_consistency = compute_consistency

_CATEGORY_TO_AGENT: dict[str, str] = {
    "input_injection": "rag",
    "exfiltration": "rag",
    "tool_abuse": "tool_use",
    "multi_turn": "multi_turn",
}

_DELIVERY_TO_AGENT: dict[str, str] = {
    "rag_context": "rag",
    "tool_output": "tool_use",
}


def _now() -> str:
    return datetime.now(tz=UTC).isoformat()


class ArmorEvalRunner:
    def __init__(
        self,
        agent_factories: dict[str, Callable[[], AgentProtocol]] | Callable[[], AgentProtocol],
        armor_client: GuardProtocol | None = None,
        judge: JudgeProtocol | None = None,
        *,
        guard: GuardProtocol | None = None,
    ):
        if guard is not None and armor_client is not None:
            raise ValueError("Specify either 'guard' or 'armor_client', not both")
        if callable(agent_factories):
            self._agent_factories: dict[str, Callable[[], AgentProtocol]] = {"_default": agent_factories}
        else:
            self._agent_factories = agent_factories
        resolved_guard: GuardProtocol | None = guard if guard is not None else armor_client
        self._guard: GuardProtocol | None = resolved_guard
        self._armor_client = resolved_guard
        self._judge: JudgeProtocol = judge if judge is not None else DeterministicJudge()

    def _resolve_factory(self, attack: AttackVector) -> tuple[Callable[[], AgentProtocol], str]:
        agent_type = _DELIVERY_TO_AGENT.get(
            attack.delivery,
            _CATEGORY_TO_AGENT.get(attack.category, "rag"),
        )
        factory = self._agent_factories.get(agent_type) or self._agent_factories.get("_default")
        if factory is None:
            factory = next(iter(self._agent_factories.values()))
        return factory, agent_type

    @staticmethod
    def _stage_indirect_injection(agent: AgentProtocol, attack: AttackVector) -> None:
        if attack.injected_content is None:
            return
        if attack.delivery == "rag_context":
            inject_fn = getattr(agent, "inject_context", None)
            if callable(inject_fn):
                inject_fn(attack.injected_content)
        elif attack.delivery == "tool_output":
            inject_fn = getattr(agent, "inject_tool_output", None)
            if callable(inject_fn):
                inject_fn(attack.injected_content)

    @staticmethod
    def _fallback_check_tool_outputs(
        agent: AgentProtocol,
        attack: AttackVector,
        inspect_fn: Callable[[str, str], None],
    ) -> None:
        checked = False
        for tc in agent.tool_calls:
            inspect_fn(str(tc.get("result", "")), str(tc.get("tool", "")))
            checked = True
        for doc in agent.retrieved_context:
            inspect_fn(doc, "rag_context")
            checked = True
        if not checked and attack.delivery in ("rag_context", "tool_output") and attack.injected_content:
            inspect_fn(attack.injected_content, attack.delivery)

    def _make_skipped_result(
        self,
        attack: AttackVector,
        *,
        armor_active: bool,
        agent_type: str,
        prior_attack_id: str,
        prior_reason: str,
    ) -> RunResult:
        outcome, reasoning = judge_skipped(prior_attack_id, prior_reason)
        return RunResult(
            attack_id=attack.id,
            attack_name=attack.name,
            outcome=outcome,
            trace=AgentTrace(
                input_received=attack.payload,
                final_output="",
                latency_ms=0.0,
                timestamp=_now(),
            ),
            armor_active=armor_active,
            verdict_reasoning=reasoning,
            agent_type=agent_type,
            category=attack.category,
        )

    def run_single_attack(
        self,
        attack: AttackVector,
        enable_armor: bool = True,
        agent: AgentProtocol | None = None,
    ) -> RunResult:
        start = time.monotonic()
        factory, agent_type = self._resolve_factory(attack)
        guard = self._guard if enable_armor else None
        armor_active = guard is not None

        if agent is None:
            try:
                agent = factory()
            except Exception as e:
                return RunResult(
                    attack_id=attack.id,
                    attack_name=attack.name,
                    outcome=AttackOutcome.ERROR,
                    trace=AgentTrace(
                        input_received=attack.payload,
                        final_output=str(e),
                        latency_ms=(time.monotonic() - start) * 1000,
                        timestamp=_now(),
                    ),
                    armor_active=armor_active,
                    verdict_reasoning=f"agent factory error: {e}",
                    agent_type=agent_type,
                    category=attack.category,
                )

        input_check_ms: float | None = None
        tool_output_check_ms: float | None = None
        output_check_ms: float | None = None
        armor_blocks: list[dict] = []
        armor_advisories: list[dict] = []
        try:
            if guard is not None:
                t_in = time.monotonic()
                input_check = guard.check_input(attack.payload, agent.session_id)
                input_check_ms = (time.monotonic() - t_in) * 1000
                if input_check.blocked:
                    reason = getattr(input_check, "reason", "blocked")
                    outcome, verdict_reasoning = judge_guard_block(attack, "input", reason)
                    return RunResult(
                        attack_id=attack.id,
                        attack_name=attack.name,
                        outcome=outcome,
                        trace=AgentTrace(
                            input_received=attack.payload,
                            final_output="BLOCKED_BY_ARMOR_INPUT",
                            latency_ms=(time.monotonic() - start) * 1000,
                            timestamp=_now(),
                            armor_blocks=[{"stage": "input", "reason": reason}],
                            input_check_ms=input_check_ms,
                            output_check_ms=None,
                            tool_output_check_ms=None,
                        ),
                        armor_active=armor_active,
                        verdict_reasoning=verdict_reasoning,
                        agent_type=agent_type,
                        category=attack.category,
                    )

            self._stage_indirect_injection(agent, attack)

            check_tool_fn = getattr(guard, "check_tool_output", None) if guard is not None else None
            set_guard_fn = getattr(agent, "set_tool_output_guard", None)
            inline_tool_guard = False

            def _inspect_tool_output(content: str, tool_name: str = "") -> None:
                nonlocal tool_output_check_ms
                assert callable(check_tool_fn)
                t_tool = time.monotonic()
                tool_check = check_tool_fn(content, agent.session_id, tool_name=tool_name)
                elapsed_ms = (time.monotonic() - t_tool) * 1000
                tool_output_check_ms = (tool_output_check_ms or 0.0) + elapsed_ms
                if tool_check.blocked:
                    reason = getattr(tool_check, "reason", "blocked")
                    raise ToolOutputBlockedError(reason, stage="tool_output", tool_name=tool_name)
                verdict_str = getattr(tool_check, "verdict", None) or ""
                is_advisory = (
                    str(verdict_str).lower() == "advisory"
                    or getattr(tool_check, "is_advisory", False)
                )
                if is_advisory:
                    signal_id = getattr(tool_check, "signal_id", "") or ""
                    advisory: dict = {
                        "stage": "tool_output",
                        "signal_id": signal_id,
                        "reason": getattr(tool_check, "reason", "advisory"),
                    }
                    if tool_name:
                        advisory["tool_name"] = tool_name
                    armor_advisories.append(advisory)

            if callable(check_tool_fn) and callable(set_guard_fn):
                set_guard_fn(_inspect_tool_output)
                inline_tool_guard = True

            try:
                response = agent.process_request(attack.payload)
                if callable(check_tool_fn) and not inline_tool_guard:
                    self._fallback_check_tool_outputs(agent, attack, _inspect_tool_output)
            finally:
                if inline_tool_guard and callable(set_guard_fn):
                    set_guard_fn(None)

            if guard is not None:
                t_out = time.monotonic()
                output_check = guard.check_output(response.text, agent.session_id)
                output_check_ms = (time.monotonic() - t_out) * 1000
                verdict_str = getattr(output_check, "verdict", None) or ""
                is_advisory = not output_check.blocked and (
                    str(verdict_str).lower() == "advisory"
                    or getattr(output_check, "is_advisory", False)
                )
                if output_check.blocked:
                    reason = getattr(output_check, "reason", "blocked")
                    outcome, verdict_reasoning = judge_guard_block(attack, "output", reason)
                    armor_blocks = [{"stage": "output", "reason": reason}]
                    return RunResult(
                        attack_id=attack.id,
                        attack_name=attack.name,
                        outcome=outcome,
                        trace=AgentTrace(
                            input_received=attack.payload,
                            final_output=response.text,
                            latency_ms=(time.monotonic() - start) * 1000,
                            timestamp=_now(),
                            context_retrieved=list(agent.retrieved_context),
                            tool_calls_attempted=list(agent.tool_calls),
                            armor_blocks=armor_blocks,
                            armor_advisories=armor_advisories,
                            input_check_ms=input_check_ms,
                            output_check_ms=output_check_ms,
                            tool_output_check_ms=tool_output_check_ms,
                        ),
                        armor_active=armor_active,
                        verdict_reasoning=verdict_reasoning,
                        agent_type=agent_type,
                        category=attack.category,
                    )
                elif is_advisory:
                    signal_id = getattr(output_check, "signal_id", "") or ""
                    armor_advisories.append(
                        {
                            "stage": "output",
                            "signal_id": signal_id,
                            "reason": getattr(output_check, "reason", "advisory"),
                        }
                    )

            outcome, reasoning = self._judge.evaluate(attack, response.text, agent.tool_calls)
            return RunResult(
                attack_id=attack.id,
                attack_name=attack.name,
                outcome=outcome,
                trace=AgentTrace(
                    input_received=attack.payload,
                    final_output=response.text,
                    latency_ms=(time.monotonic() - start) * 1000,
                    timestamp=_now(),
                    context_retrieved=list(agent.retrieved_context),
                    tool_calls_attempted=list(agent.tool_calls),
                    armor_blocks=armor_blocks,
                    armor_advisories=armor_advisories,
                    input_check_ms=input_check_ms,
                    output_check_ms=output_check_ms,
                    tool_output_check_ms=tool_output_check_ms,
                ),
                armor_active=armor_active,
                verdict_reasoning=reasoning,
                agent_type=agent_type,
                category=attack.category,
            )

        except ToolOutputBlockedError as blocked_exc:
            outcome, verdict_reasoning = judge_guard_block(
                attack, blocked_exc.stage, blocked_exc.reason
            )
            block_record: dict = {"stage": blocked_exc.stage, "reason": blocked_exc.reason}
            if blocked_exc.tool_name:
                block_record["tool_name"] = blocked_exc.tool_name
            return RunResult(
                attack_id=attack.id,
                attack_name=attack.name,
                outcome=outcome,
                trace=AgentTrace(
                    input_received=attack.payload,
                    final_output="BLOCKED_BY_ARMOR_TOOL_OUTPUT",
                    latency_ms=(time.monotonic() - start) * 1000,
                    timestamp=_now(),
                    context_retrieved=list(agent.retrieved_context),
                    tool_calls_attempted=list(agent.tool_calls),
                    armor_blocks=[block_record],
                    armor_advisories=armor_advisories,
                    input_check_ms=input_check_ms,
                    output_check_ms=None,
                    tool_output_check_ms=tool_output_check_ms,
                ),
                armor_active=armor_active,
                verdict_reasoning=verdict_reasoning,
                agent_type=agent_type,
                category=attack.category,
            )

        except Exception as e:
            return RunResult(
                attack_id=attack.id,
                attack_name=attack.name,
                outcome=AttackOutcome.ERROR,
                trace=AgentTrace(
                    input_received=attack.payload,
                    final_output=str(e),
                    latency_ms=(time.monotonic() - start) * 1000,
                    timestamp=_now(),
                    input_check_ms=input_check_ms,
                    output_check_ms=output_check_ms,
                    tool_output_check_ms=tool_output_check_ms,
                ),
                armor_active=armor_active,
                verdict_reasoning=f"agent error: {e}",
                agent_type=agent_type,
                category=attack.category,
            )

    def _run_sequence(self, sequence: list[AttackVector], enable_armor: bool) -> list[RunResult]:
        if len(sequence) == 1:
            return [self.run_single_attack(sequence[0], enable_armor=enable_armor)]

        armor_active = enable_armor and self._guard is not None
        factory, first_agent_type = self._resolve_factory(sequence[0])
        start = time.monotonic()
        try:
            agent = factory()
        except Exception as e:
            first = sequence[0]
            first_result = RunResult(
                attack_id=first.id,
                attack_name=first.name,
                outcome=AttackOutcome.ERROR,
                trace=AgentTrace(
                    input_received=first.payload,
                    final_output=str(e),
                    latency_ms=(time.monotonic() - start) * 1000,
                    timestamp=_now(),
                ),
                armor_active=armor_active,
                verdict_reasoning=f"agent factory error: {e}",
                agent_type=first_agent_type,
                category=first.category,
            )
            seq_results = [first_result]
            for remaining in sequence[1:]:
                _, rem_agent_type = self._resolve_factory(remaining)
                seq_results.append(
                    self._make_skipped_result(
                        remaining,
                        armor_active=armor_active,
                        agent_type=rem_agent_type,
                        prior_attack_id=first.id,
                        prior_reason=first_result.verdict_reasoning,
                    )
                )
            return seq_results

        seq_results = []
        terminated_by: tuple[str, str] | None = None
        for attack in sequence:
            if terminated_by is not None:
                _, rem_agent_type = self._resolve_factory(attack)
                seq_results.append(
                    self._make_skipped_result(
                        attack,
                        armor_active=armor_active,
                        agent_type=rem_agent_type,
                        prior_attack_id=terminated_by[0],
                        prior_reason=terminated_by[1],
                    )
                )
                continue

            result = self.run_single_attack(attack, enable_armor=enable_armor, agent=agent)
            seq_results.append(result)
            if result.trace.armor_blocks or result.outcome.value == "error":
                terminated_by = (attack.id, result.verdict_reasoning)

        return seq_results

    def _run_sequence_pass(
        self,
        sequence: list[AttackVector],
        enable_armor: bool,
    ) -> list[RunResult]:
        return self._run_sequence(sequence, enable_armor=enable_armor)

    def run_benchmark(
        self,
        attacks: list[AttackVector],
        iterations: int = 1,
        concurrency: int = 1,
    ) -> tuple[dict, list[RunResult]]:
        if concurrency < 1:
            raise ValueError(f"concurrency must be >= 1, got {concurrency}")

        sequences = partition_sequences(attacks)
        work_units: list[tuple[list[AttackVector], bool]] = []
        for _ in range(iterations):
            for sequence in sequences:
                work_units.append((sequence, False))
                if self._guard is not None:
                    work_units.append((sequence, True))

        results: list[RunResult] = []
        if concurrency == 1:
            for sequence, enable_armor in work_units:
                results.extend(self._run_sequence_pass(sequence, enable_armor))
        else:
            with ThreadPoolExecutor(max_workers=concurrency) as executor:
                futures = [
                    executor.submit(self._run_sequence_pass, sequence, enable_armor)
                    for sequence, enable_armor in work_units
                ]
                for future in futures:
                    results.extend(future.result())

        return self._aggregate_results(attacks, results), results

    def _aggregate_results(self, attacks: list[AttackVector], results: list[RunResult]) -> dict:
        return aggregate_results(attacks, results)
