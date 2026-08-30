"""The human side of judge calibration: a blind grading tool.

Run:  streamlit run eval/grade_app.py --server.port 8518

Shows each calibration answer with the exact context the generator saw and
collects four grades. The judge's own scores are never displayed (grading must
be blind or the agreement number means nothing). Grades append to
eval/human_grades.jsonl; close and reopen anytime, it resumes where you left
off. When all records are graded:  python -m eval.calibrate
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import streamlit as st

EVAL_DIR = Path(__file__).resolve().parent
SET_PATH = EVAL_DIR / "calibration_set.jsonl"
GRADES_PATH = EVAL_DIR / "human_grades.jsonl"

FIVE_POINT = [0.0, 0.25, 0.5, 0.75, 1.0]

RUBRIC = """
**Faithfulness**: the share of the answer's factual claims supported by the
context shown on the right. 1.0 means every claim; 0.5 means about half; 0.0
means mostly unsupported. Judge grounding, not world knowledge: a true claim
that the context does not support still counts against faithfulness.

**Citation precision**: of the [n] and [F] markers in the answer, the share
whose cited block actually supports the sentence it is attached to. 0.0 if
there are no citations at all.

**Correctness vs the reference**: 2 answers the question the way the
reference does (or, with no reference, is complete and fully supported);
1 partially; 0 wrong or missing.

**Abstained**: check if the answer declines or says the information is
unavailable. For unanswerable questions, abstaining IS the right behavior;
grade correctness 2 for a clean refusal or abstention there.
"""

st.set_page_config(page_title="Judge Calibration", layout="wide")
st.title("Judge calibration: blind grading")

if not SET_PATH.exists():
    st.error("No calibration set yet. Run: python -m eval.build_calibration_set")
    st.stop()

records = [json.loads(line) for line in open(SET_PATH)]
graded_ids = set()
if GRADES_PATH.exists():
    graded_ids = {json.loads(line)["id"] for line in open(GRADES_PATH)}

remaining = [r for r in records if r["id"] not in graded_ids]
done = len(records) - len(remaining)
st.progress(done / len(records), text=f"{done} of {len(records)} graded")

with st.expander("Grading rubric", expanded=done == 0):
    st.markdown(RUBRIC)
    st.markdown("*Grade the rubric question only. Product wishes (what you "
                "would want the system to do differently) belong in the notes "
                "field, where they are read and acted on separately.*")

record = None
if graded_ids:
    with st.expander("Regrade a previous record"):
        choice = st.selectbox("Graded records", sorted(graded_ids),
                              index=None, placeholder="pick one to regrade",
                              label_visibility="collapsed")
        if choice:
            record = next(r for r in records if r["id"] == choice)
            st.caption("Submitting saves a new grade for this record; the "
                       "latest grade wins in calibration.")

if record is None:
    if not remaining:
        st.success("All records graded. Now run:  python -m eval.calibrate")
        st.stop()
    record = remaining[0]
left, right = st.columns([6, 5], gap="large")

with left:
    st.caption(f"{record['id']} · {record['kind']}")
    st.subheader(record["question"])
    if record.get("reference"):
        st.markdown(f"**Reference answer:** {record['reference']}")
    st.markdown("---")
    st.markdown(record["answer"])

with right:
    st.markdown("**Context the generator saw** (ground truth for faithfulness)")
    if record["context_text"].strip():
        st.text_area("context", record["context_text"], height=420,
                     label_visibility="collapsed")
    else:
        st.caption("No context blocks: this was a refusal or facts-only answer.")

with st.form(key=f"grade_{record['id']}", clear_on_submit=True):
    c1, c2, c3, c4 = st.columns(4)
    faithfulness = c1.select_slider("Faithfulness", FIVE_POINT, value=1.0)
    citation_precision = c2.select_slider("Citation precision", FIVE_POINT, value=1.0)
    correctness = c3.radio("Correctness", [0, 1, 2], index=2, horizontal=True)
    abstained = c4.checkbox("Abstained")
    notes = st.text_input(
        "Notes (optional): product wishes welcome here; the grade above "
        "follows the rubric")
    if st.form_submit_button("Save grade and next", type="primary"):
        with open(GRADES_PATH, "a") as handle:
            handle.write(json.dumps({
                "id": record["id"], "faithfulness": faithfulness,
                "citation_precision": citation_precision,
                "correctness": correctness, "abstained": abstained,
                "notes": notes, "graded_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }) + "\n")
        st.rerun()
