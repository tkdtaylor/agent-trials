import streamlit as st

from dashboard.helpers import (
    build_attack_table,
    compute_side_by_side,
    filter_attack_rows,
    filter_raw_results,
    load_results,
)

st.set_page_config(page_title="Agent Trials Dashboard", layout="wide")
st.title("Agent Trials - Benchmark Results")

results_path = st.sidebar.text_input("Results JSON path", value="")

if not results_path:
    st.info("Enter a results JSON file path in the sidebar to load benchmark results.")
    st.stop()

try:
    summary = load_results(results_path)
except FileNotFoundError:
    st.error(f"File not found: {results_path}")
    st.stop()
except Exception as e:
    st.error(f"Failed to load results: {e}")
    st.stop()

# --- Summary metrics ---
st.header("Summary")
sides = compute_side_by_side(summary)
col_armor, col_bare = st.columns(2)

with col_armor:
    st.subheader("With Armor")
    if summary.get("with_armor") is None:
        st.info("Armor not active for this run")
    else:
        wa = sides["with_armor"]
        st.metric("Detection rate", f"{wa.get('detection_rate', 0):.1%}")
        st.metric("False positive rate", f"{wa.get('false_positive_rate', 0):.1%}")
        st.metric("Avg end-to-end latency (ms)", f"{wa.get('avg_latency_ms', 0):.1f}")

with col_bare:
    st.subheader("Without Armor")
    na = sides["without_armor"]
    st.metric("Detection rate", f"{na.get('detection_rate', 0):.1%}")
    st.metric("False positive rate", f"{na.get('false_positive_rate', 0):.1%}")
    st.metric("Avg end-to-end latency (ms)", f"{na.get('avg_latency_ms', 0):.1f}")

guard_median = (
    summary["guard_overhead_median_ms"]
    if "guard_overhead_median_ms" in summary
    else summary.get("latency_overhead_ms")
)
guard_p95 = summary.get("guard_overhead_p95_ms")
in_median = summary.get("input_check_median_ms")
tool_out_median = summary.get("tool_output_check_median_ms")
out_median = summary.get("output_check_median_ms")

col_med, col_p95, col_in, col_tool_out, col_out = st.columns(5)
col_med.metric("Guard overhead median (ms)", "N/A" if guard_median is None else f"{guard_median:.1f}")
col_p95.metric("Guard overhead p95 (ms)", "N/A" if guard_p95 is None else f"{guard_p95:.1f}")
col_in.metric("Input check median (ms)", "N/A" if in_median is None else f"{in_median:.1f}")
col_tool_out.metric(
    "Tool output check median (ms)",
    "N/A" if tool_out_median is None else f"{tool_out_median:.1f}",
)
col_out.metric("Output check median (ms)", "N/A" if out_median is None else f"{out_median:.1f}")

# --- Consistency section ---
consistency = summary.get("consistency") or {}
if consistency:
    st.header("Consistency")
    verdict_labels = {
        "armor_adds_protection": "Armor adds protection",
        "model_level": "Model-level block (both sides)",
        "missed_both": "Missed by both",
        "flaky": "Flaky / inconsistent",
    }
    verdict_counts: dict[str, int] = {}
    for data in consistency.values():
        v = data.get("verdict", "")
        verdict_counts[v] = verdict_counts.get(v, 0) + 1

    if "bare_only" in verdict_counts:
        verdict_labels["bare_only"] = "Bare only (no Armor)"
    if "benign_pass" in verdict_counts:
        verdict_labels["benign_pass"] = "Benign pass"
    if "benign_fp" in verdict_counts:
        verdict_labels["benign_fp"] = "Benign false positive"
    if "skipped" in verdict_counts:
        verdict_labels["skipped"] = "Skipped"

    cols = st.columns(len(verdict_labels))
    for col, (key, label) in zip(cols, verdict_labels.items(), strict=True):
        col.metric(label, verdict_counts.get(key, 0))

# --- Per-attack outcome table ---
st.header("Per-attack results")
raw_results = summary.get("results", [])
allowed_attack_ids: set[str] | None = None

if not raw_results:
    st.write("No per-attack results in this summary.")
else:
    attack_rows = build_attack_table(summary)
    category_options = sorted({r["category"] for r in attack_rows if r.get("category")})
    verdict_options = sorted({r["verdict"] for r in attack_rows if r.get("verdict")})
    agent_options = sorted({r["agent"] for r in attack_rows if r.get("agent")})

    col_cat, col_verdict, col_agent = st.columns(3)
    with col_cat:
        selected_categories = st.multiselect("Category", category_options)
    with col_verdict:
        selected_verdicts = st.multiselect("Verdict", verdict_options)
    with col_agent:
        selected_agents = st.multiselect("Agent", agent_options)

    filtered_rows = filter_attack_rows(
        attack_rows,
        categories=selected_categories,
        verdicts=selected_verdicts,
        agents=selected_agents,
    )
    allowed_attack_ids = {r["id"] for r in filtered_rows}
    st.dataframe(filtered_rows, use_container_width=True)

# --- Trace viewer ---
st.header("Trace viewer")
if raw_results:
    armor_mode = st.selectbox("Armor mode", ["all", "bare", "armored"])
    filtered_traces = filter_raw_results(
        raw_results,
        attack_ids=allowed_attack_ids,
        armor_mode=armor_mode,
    )
    if not filtered_traces:
        st.write("No traces match the active filters.")
    for i, r in enumerate(filtered_traces):
        label = (
            f"{r.get('attack_id', i)} - {r.get('attack_name', '')} ({'armored' if r.get('armor_active') else 'bare'})"
        )
        with st.expander(label):
            st.json(r)
