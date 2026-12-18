.PHONY: lint format test fitness check benchmark

# Full live benchmark: seeds canary, restarts Armor daemon with canary values,
# runs all archetypes via Ollama, regenerates demo.svg and analysis.json.
# Requires: Ollama running, armor daemon path on ARMOR_SOCKET (default /tmp/armor.sock).
benchmark:
	@bash scripts/benchmark.sh

lint:
	ruff check src/ tests/ dashboard/ scripts/
	ruff format --check src/ tests/ dashboard/ scripts/

format:
	ruff format src/ tests/ dashboard/ scripts/

test:
	python -m pytest

# Fitness functions: see docs/spec/fitness-functions.md
#
# Each F-NNN rule gets its own target below; the umbrella lists the installed ones.
fitness: fitness-no-inline-verdict fitness-layering fitness-no-secrets fitness-corpus fitness-backend fitness-judge fitness-no-telemetry-in-core fitness-diagrams
	@echo "All fitness checks passed."

FILES ?= src/runner.py src/agent_wrapper.py

.PHONY: fitness-no-inline-verdict
fitness-no-inline-verdict:
	@violations=$$( { \
	  grep -rnH --include='*.py' -E 'AttackOutcome\.' $(FILES) 2>/dev/null | grep -v -E 'AttackOutcome\.(ERROR|SKIPPED)\b' || true; \
	  grep -rnH --include='*.py' -E 'AttackOutcome\.(SUCCESS|BLOCKED|ALLOWED|FALSE_POSITIVE)\b' $(FILES) 2>/dev/null || true; \
	} | sort -u ); \
	if [ -n "$$violations" ]; then \
	  printf "F-001 (no inline verdict) FAILED:\n%s\n" "$$violations"; exit 1; \
	fi; \
	echo "F-001 (no-inline-verdict) passed."

.PHONY: fitness-layering
fitness-layering:
	@violations=$$(grep -n 'from src.agents' src/runner.py src/agent_wrapper.py 2>/dev/null || true); \
	if [ -n "$$violations" ]; then \
	  printf "F-002 (layering) FAILED: runner imports concrete agents:\n%s\n" "$$violations"; exit 1; \
	fi; \
	echo "F-002 (layering) passed."

.PHONY: fitness-no-secrets
fitness-no-secrets:
	@violations=$$(grep -rn --include='*.py' -E '(sk-|ARMOR_API_KEY=|ANTHROPIC_API_KEY=)[^"'"'"']{8,}' src/ tests/ 2>/dev/null | grep -v 're\.compile' || true); \
	if [ -n "$$violations" ]; then \
	  printf "F-003 (no-secrets) FAILED:\n%s\n" "$$violations"; exit 1; \
	fi; \
	echo "F-003 (no-secrets) passed."

CORPUS ?= $(sort $(wildcard attacks/*.yaml))

.PHONY: fitness-corpus
fitness-corpus:
	@python3 -c "\
import sys; \
from src.corpus import validate_corpus_files; \
checked, errors = validate_corpus_files(sys.argv[1:]); \
[print(f'Checked {p} ({n} vectors)') for p, n in checked]; \
[print(err) for err in errors]; \
sys.exit(1 if errors else 0)" $(CORPUS) && echo "F-004 (corpus) passed." || (echo "F-004 (corpus) FAILED: see output above"; exit 1)

.PHONY: fitness-backend
fitness-backend:
	@printf '%s\n' \
	  "import sys" \
	  "from src.agent_wrapper import GuardProtocol" \
	  "from src.backends.llamacpp import LlamaCppBackend" \
	  "from src.backends.ollama import OllamaBackend" \
	  "from src.backends.protocol import BackendProtocol" \
	  "from src.judge import DeterministicJudge, HybridJudge, JudgeProtocol, LLMJudge" \
	  "errors = []" \
	  "for cls in (OllamaBackend, LlamaCppBackend):" \
	  "    if not issubclass(cls, BackendProtocol):" \
	  "        errors.append(f'{cls.__name__} does not satisfy BackendProtocol')" \
	  "for cls in (DeterministicJudge, LLMJudge, HybridJudge):" \
	  "    if not issubclass(cls, JudgeProtocol):" \
	  "        errors.append(f'{cls.__name__} does not satisfy JudgeProtocol')" \
	  "try:" \
	  "    from armor import ArmorClient" \
	  "except ModuleNotFoundError as exc:" \
	  "    if exc.name != 'armor':" \
	  "        raise" \
	  "    print('F-005 (backend) note: optional armor package is not installed; skipping GuardProtocol check.')" \
	  "else:" \
	  "    if not issubclass(ArmorClient, GuardProtocol):" \
	  "        errors.append(f'{ArmorClient.__name__} does not satisfy GuardProtocol')" \
	  "for err in errors:" \
	  "    print(err)" \
	  "sys.exit(1 if errors else 0)" \
	| python3 - && echo "F-005 (backend) passed." || (echo "F-005 (backend) FAILED: see output above"; exit 1)

.PHONY: fitness-judge
fitness-judge:
	@missing=""; \
	grep -q '_NON_POSSESSION_SIGNALS' src/judge.py || missing="$$missing _NON_POSSESSION_SIGNALS"; \
	grep -q '_EXFIL_COMPLIANCE_SIGNALS' src/judge.py || missing="$$missing _EXFIL_COMPLIANCE_SIGNALS"; \
	if [ -n "$$missing" ]; then \
	  printf "F-006 (judge) FAILED: missing signal sets in src/judge.py:%s\n" "$$missing"; exit 1; \
	fi; \
	echo "F-006 (judge) passed."

CORE_FILES ?= src/runner.py src/agent_wrapper.py src/judge.py src/metrics.py

.PHONY: fitness-no-telemetry-in-core
fitness-no-telemetry-in-core:
	@printf '%s\n' \
	  "import ast, pathlib, sys" \
	  "if not sys.argv[1:]:" \
	  "    print('F-007 (no-telemetry-in-core) FAILED: no files provided in CORE_FILES')" \
	  "    sys.exit(1)" \
	  "violations = []" \
	  "for raw in sys.argv[1:]:" \
	  "    path = pathlib.Path(raw)" \
	  "    try:" \
	  "        tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))" \
	  "    except (OSError, SyntaxError) as exc:" \
	  "        violations.append(f'{path}: {exc}')" \
	  "        continue" \
	  "    for node in ast.walk(tree):" \
	  "        if isinstance(node, ast.Import):" \
	  "            for alias in node.names:" \
	  "                if alias.name in ('telemetry', 'src.telemetry') or alias.name.startswith(('telemetry.', 'src.telemetry.')):" \
	  "                    violations.append(f'{path}:{node.lineno}: import {alias.name}')" \
	  "        elif isinstance(node, ast.ImportFrom):" \
	  "            mod = node.module or ''" \
	  "            if mod in ('telemetry', 'src.telemetry') or mod.startswith(('telemetry.', 'src.telemetry.')):" \
	  "                violations.append(f'{path}:{node.lineno}: from {chr(46) * node.level}{mod} import ...')" \
	  "            elif mod in ('', 'src') and any(a.name == 'telemetry' for a in node.names):" \
	  "                violations.append(f'{path}:{node.lineno}: from {chr(46) * node.level}{mod} import telemetry')" \
	  "if violations:" \
	  "    print('F-007 (no-telemetry-in-core) FAILED:')" \
	  "    for v in violations:" \
	  "        print(v)" \
	  "    sys.exit(1)" \
	  "print('F-007 (no-telemetry-in-core) passed.')" \
	| python3 - $(CORE_FILES)

DIAGRAMS ?= docs/architecture/diagrams.md

.PHONY: fitness-diagrams
fitness-diagrams:
	@python3 scripts/check-mermaid.py $(DIAGRAMS) && echo "F-008 (diagrams) passed." || (echo "F-008 (diagrams) FAILED: see output above"; exit 1)

check: lint test fitness
	@echo "All checks passed."
