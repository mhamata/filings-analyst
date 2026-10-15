// One shared fixture is graded by the browser (gradeCheck) here and by the
// server (fa.user_work.thesis.grade_check) in tests/test_user_work_thesis.py,
// so POST /api/work/thesis/grade cannot drift from the terminal's NOTE window.
import { describe, expect, it } from "vitest";
import { gradeCheck, type ThesisCheck } from "../src/terminal/windows/thesis";
import parityText from "./fixtures/user_work/thesis-parity.json?raw";

interface ParityCase { metrics: string | null; check: ThesisCheck; expected: ReturnType<typeof gradeCheck> }
const parity = JSON.parse(parityText) as {
  metrics: Record<string, Parameters<typeof gradeCheck>[1]>; cases: ParityCase[];
};

describe("thesis grader parity fixture", () => {
  it.each(parity.cases.map((entry) => [`${entry.metrics}-${entry.check.id}`, entry] as const))("grades %s as recorded", (_name, entry) => {
    expect(gradeCheck(entry.check, entry.metrics ? parity.metrics[entry.metrics] : undefined)).toEqual(entry.expected);
  });

  it("covers every grade state", () => {
    expect(new Set(parity.cases.map((entry) => entry.expected.state))).toEqual(new Set(["met", "missed", "na", "pend"]));
  });
});
