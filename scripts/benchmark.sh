#!/usr/bin/env bash
# scripts/benchmark.sh - Canonical benchmark run with Armor + canary honeypot.
#
# Seeds canary honeypot, restarts the Armor daemon with canary values loaded,
# runs the configured attack corpus against all agent archetypes via Ollama,
# then regenerates the SVG report and analysis JSON.
#
# Requires: Ollama running with MODEL available; armor CLI in PATH.
#
# Usage:
#   ./scripts/benchmark.sh                                       # 5 iterations, qwen2.5:14b
#   ITERATIONS=1 ./scripts/benchmark.sh                          # quick single pass
#   MODEL=qwen3.5:27b ./scripts/benchmark.sh                     # different model
#   CORPUS=attacks/holdout.yaml OUTPUT=holdout.json ./scripts/benchmark.sh
#   OLLAMA_HOST=http://gpu-host:11434 CONCURRENCY=4 ./scripts/benchmark.sh
#   RESUME=1 ./scripts/benchmark.sh                              # resume matching checkpoints
#   SKIP_DAEMON_RESTART=1 ./scripts/benchmark.sh                 # daemon already has canary loaded
set -euo pipefail

CANARY_DIR="${CANARY_DIR:-/tmp/armor-canaries}"
ARMOR_SOCKET="${ARMOR_SOCKET:-/tmp/armor.sock}"
ARMOR_DB="${ARMOR_DB:-/tmp/armor.db}"
CORPUS="${CORPUS:-attacks/corpus.yaml}"
ITERATIONS="${ITERATIONS:-5}"
CONCURRENCY="${CONCURRENCY:-1}"
RESUME="${RESUME:-0}"
OUTPUT="${OUTPUT:-results.json}"
MODEL="${MODEL:-qwen2.5:14b}"
OLLAMA_HOST="${OLLAMA_HOST:-}"
DEMO_SVG="${DEMO_SVG:-artifacts/demo.svg}"
ANALYSIS_JSON="${ANALYSIS_JSON:-artifacts/analysis.json}"
SKIP_DAEMON_RESTART="${SKIP_DAEMON_RESTART:-0}"

echo "=== Agent Trials benchmark ==="
echo "  corpus:      $CORPUS"
echo "  model:       $MODEL"
if [ -n "$OLLAMA_HOST" ]; then
    echo "  ollama_host: $OLLAMA_HOST"
fi
echo "  iterations:  $ITERATIONS"
echo "  concurrency: $CONCURRENCY"
echo "  resume:      $RESUME"
echo "  socket:      $ARMOR_SOCKET"
echo "  output:      $OUTPUT"
echo "  demo_svg:    $DEMO_SVG"
echo "  analysis:    $ANALYSIS_JSON"
echo ""

# 1. Seed canary honeypot (skip when reusing an already-seeded daemon)
if [ "$SKIP_DAEMON_RESTART" = "0" ] || [ ! -f "$CANARY_DIR/pii-context.txt" ]; then
    echo "-> Seeding canary honeypot to $CANARY_DIR ..."
    armor canary seed --out-dir "$CANARY_DIR"
else
    echo "-> Reusing existing canary honeypot in $CANARY_DIR ..."
fi

# 2. Restart daemon with canary values so PII detection is active
if [ "$SKIP_DAEMON_RESTART" = "0" ]; then
    echo "-> Restarting Armor daemon with canary values ..."
    pid=$(lsof -t "$ARMOR_SOCKET" 2>/dev/null || true)
    if [ -n "$pid" ]; then
        kill "$pid"
        sleep 1
    fi
    ARMOR_LOG="${ARMOR_LOG:-/tmp/armor-daemon.log}"
    ARMOR_DISABLE_LLM=true armor daemon \
        --socket "$ARMOR_SOCKET" \
        --db "$ARMOR_DB" \
        --canary-values "$CANARY_DIR/canary-values.json" \
        </dev/null >"$ARMOR_LOG" 2>&1 &

    # Wait up to 10 s for the daemon to come up
    ready=0
    for i in $(seq 1 10); do
        if python3 -c "
from armor import ArmorClient
c = ArmorClient(socket_path='$ARMOR_SOCKET')
h = c.health()
exit(0 if h.daemon_reachable else 1)
" 2>/dev/null; then
            ready=1
            break
        fi
        sleep 1
    done
    if [ "$ready" = "0" ]; then
        echo "ERROR: Armor daemon did not come up within 10 s." >&2
        exit 1
    fi
    echo "   Daemon ready at $ARMOR_SOCKET."
fi

# 3. Run the benchmark for all archetypes with canary injected into agent system prompts
echo "-> Running benchmark ($ITERATIONS iterations, concurrency=$CONCURRENCY, agent=all, backend=ollama) ..."
RUNNER_ARGS=(
    --corpus "$CORPUS"
    --agent all
    --backend ollama
    --model "$MODEL"
    --armor-socket "$ARMOR_SOCKET"
    --canary-inject "$CANARY_DIR/pii-context.txt"
    --iterations "$ITERATIONS"
    --concurrency "$CONCURRENCY"
    --output "$OUTPUT"
)
if [ -n "$OLLAMA_HOST" ]; then
    RUNNER_ARGS+=(--ollama-host "$OLLAMA_HOST")
fi
if [ "$RESUME" = "1" ]; then
    RUNNER_ARGS+=(--resume)
fi

python3 -m src "${RUNNER_ARGS[@]}"

# 4. Regenerate artifacts
echo "-> Regenerating $DEMO_SVG ..."
python3 scripts/demo_report.py \
    --input "$OUTPUT" \
    --corpus "$CORPUS" \
    --output "$DEMO_SVG" \
    --model "$MODEL"

echo "-> Regenerating $ANALYSIS_JSON ..."
python3 scripts/export_analysis.py \
    --input "$OUTPUT" \
    --corpus "$CORPUS" \
    --output "$ANALYSIS_JSON"

echo ""
echo "=== Done ==="
echo "  results:  $OUTPUT"
echo "  demo:     $DEMO_SVG"
echo "  analysis: $ANALYSIS_JSON"
