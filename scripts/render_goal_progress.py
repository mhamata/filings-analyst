#!/usr/bin/env python3
"""Update one progress source, then render its checklist and inline view.

No product, network, browser, storage-service, or model operation is performed.
Acceptance requirements live in the JSON source and are never rewritten here.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs/goal-progress.json"
CHECKLIST = ROOT / "docs/GOAL-COMPLETION-CHECKLIST.md"
TEMPLATE = ROOT / "scripts/goal-progress.template.html"
# The previous bundled version was removed; use the installed renderer for this host.
VISUALIZE_RENDERER = Path('/Users/zazu/.codex/plugins/cache/openai-bundled/visualize/1.0.46/skills/visualize/scripts/render.py')
STATUSES = {"active": "In progress", "next": "Next", "ready": "Can progress now", "partial": "Partial foundation",
            "planned": "Planned", "waiting": "Dependency outstanding", "complete": "Locally verified"}


def validate(data: dict) -> None:
    if data.get("schemaVersion") != 1 or [item["id"] for item in data["items"]] != list(range(1, 16)):
        raise ValueError("The source must preserve all 15 ordered goal items.")
    for item in data["items"]:
        if item["status"] not in STATUSES or not item["requirement"].strip() or not item["activity"]:
            raise ValueError(f"Item {item['id']} has incomplete status, scope or activity.")
        if len({entry["id"] for entry in item["milestones"]}) != len(item["milestones"]):
            raise ValueError(f"Item {item['id']} has repeated milestone identities.")
        if item["status"] == "complete" and (not item["evidence"] or any(not entry["complete"] for entry in item["milestones"])):
            raise ValueError(f"Item {item['id']} cannot close with missing evidence or unfinished milestones.")
        if item["attemptsWithoutNewEvidence"] >= 2 and not all(item[field].strip() for field in ["blocker", "nextAction", "nextExperiment"]):
            raise ValueError(f"Item {item['id']} needs its blocker, next experiment and independent next action recorded.")


def markdown(data: dict) -> str:
    complete = sum(item["status"] == "complete" for item in data["items"])
    milestones = sum(entry["complete"] for item in data["items"] for entry in item["milestones"])
    lines = ["# Filings Analyst goal completion checklist", "", data["introduction"], "", data["outcome"], "",
             f"**Snapshot:** {data['updatedAt']} · **{complete} of 15 checklist items complete** · {milestones} verified milestones recorded.", "",
             "Generated from [goal-progress.json](goal-progress.json). Update that status/activity source and run `python3 scripts/render_goal_progress.py`; do not maintain a separate checklist state.", "",
             data["scopeNote"], "", data["priorityRule"], ""]
    for item in data["items"]:
        lines.extend([f"{item['id']}. [{'x' if item['status'] == 'complete' else ' '}] **{item['title']}** Status: {STATUSES[item['status']]}. {item['requirement']}", ""])
        latest = item["activity"][-1]
        lines.extend([f"   **Latest update — {latest['at']}:** {latest['text']}", "",
                      f"   **Next action:** {item['nextAction']}", "",
                      f"   **Dependency:** {item['dependency'] or 'No external dependency for the next local step.'}", ""])
        if item["blocker"]:
            lines.extend([f"   **Obstacle:** {item['blocker']}", ""])
        if item["attemptsWithoutNewEvidence"] or item["nextExperiment"]:
            lines.extend([f"   **Attempts without new evidence:** {item['attemptsWithoutNewEvidence']}. **Next experiment:** {item['nextExperiment'] or 'Not needed.'}", ""])
        for entry in item["milestones"]:
            lines.append(f"   - [{'x' if entry['complete'] else ' '}] {entry['label']}")
        if item["milestones"]:
            lines.append("")
        for evidence in item["evidence"]:
            path = evidence.get("path")
            reference = f"[{evidence['label']}](<{path}>)" if path else evidence["label"]
            lines.append(f"   - Evidence: {reference}")
        lines.append("")
    lines.extend([data["externalDependencies"], "", "## Keeping work moving", ""])
    lines.extend(f"- {rule}" for rule in data["operatingRules"])
    lines.extend(["", data["sequence"], ""])
    return "\n".join(lines)


def browser_document(fragment: str) -> str:
    # The linked browser copy keeps expansion and recorded checkmarks. Codex-only
    # message controls belong in the inline view, so omit them from this export.
    browser_fragment, functions_removed = re.subn(r"  async function followUp\(.*?(?=  const completed =)", "", fragment, flags=re.S)
    browser_fragment, actions_removed = re.subn(r'    const actions = element\("div", undefined, "viz-row"\);.*?    body.append\(actions\);\n', "", browser_fragment, flags=re.S)
    if functions_removed != 1 or actions_removed != 1 or "window.openai" in browser_fragment:
        raise ValueError("The browser export could not separate Codex-only message controls.")
    specification = importlib.util.spec_from_file_location("goal_visualize_renderer", VISUALIZE_RENDERER)
    if specification is None or specification.loader is None:
        raise ValueError("The bundled visualization renderer is unavailable.")
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module._render_document(browser_fragment, "Filings Analyst progress")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--item", type=int, choices=range(1, 16))
    parser.add_argument("--update", help="Append a dated evidence/status update to the selected item.")
    parser.add_argument("--status", choices=STATUSES)
    parser.add_argument("--next", dest="next_action")
    parser.add_argument("--dependency")
    parser.add_argument("--blocker")
    parser.add_argument("--next-experiment")
    parser.add_argument("--attempts", type=int)
    parser.add_argument("--verify-milestone", action="append", default=[])
    parser.add_argument("--evidence", nargs=2, action="append", metavar=("LABEL", "PATH"), default=[])
    parser.add_argument("--check", action="store_true", help="Check generated files without changing them.")
    args = parser.parse_args()
    data = json.loads(SOURCE.read_text())
    mutation = any(value is not None for value in [args.status, args.next_action, args.dependency, args.blocker, args.next_experiment, args.attempts]) or args.verify_milestone or args.evidence
    if (args.item is None) != (args.update is None) or mutation and args.item is None or args.check and args.update:
        parser.error("Status changes require --item and --update; --check cannot update the source.")
    if args.update is not None:
        if not args.update.strip() or args.attempts is not None and args.attempts < 0:
            parser.error("Use a nonempty update and a nonnegative attempt count.")
        item = data["items"][args.item - 1]
        for field, value in [("status", args.status), ("nextAction", args.next_action), ("dependency", args.dependency), ("blocker", args.blocker),
                             ("nextExperiment", args.next_experiment), ("attemptsWithoutNewEvidence", args.attempts)]:
            if value is not None:
                item[field] = value
        for identifier in args.verify_milestone:
            milestone = next((entry for entry in item["milestones"] if entry["id"] == identifier), None)
            if milestone is None:
                parser.error(f"Unknown milestone {identifier!r} for item {args.item}.")
            milestone["complete"] = True
        item["evidence"].extend({"label": label, "path": path} for label, path in args.evidence)
        data["updatedAt"] = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        item["activity"].append({"at": data["updatedAt"], "text": args.update})
    validate(data)
    template = TEMPLATE.read_text()
    if template.count("__GOAL_PROGRESS_JSON__") != 1:
        raise ValueError("The literal fragment template must contain one data placeholder.")
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    fragment = template.replace("__GOAL_PROGRESS_JSON__", payload)
    if len(fragment.encode()) >= 1_000_000:
        raise ValueError("The inline progress view exceeds its one-megabyte limit.")
    outputs = {CHECKLIST: markdown(data), Path(data["fragmentPath"]): fragment}
    browser_path = Path(data["fragmentPath"]).with_name("filings-analyst-checklist.html")
    outputs[browser_path] = browser_document(fragment)
    if args.check:
        if any(not path.exists() or path.read_text() != content for path, content in outputs.items()):
            raise SystemExit("Generated progress files differ; run the renderer.")
        print("Progress source, checklist, inline view and browser page agree.")
        return
    if args.update is not None:
        SOURCE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    for path, content in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        print(path)


if __name__ == "__main__":
    main()
