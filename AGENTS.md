# Project build direction

Use [the standing build mandate](docs/BUILD-MANDATE.md) when choosing and evaluating continued work. The user wants Filings Analyst to earn clients' trust and deliver more value than AlphaSense through demonstrated research outcomes. Hedge funds, financial advisors, asset managers, research teams, family offices, corporate research professionals, and individual investors are core intended audiences.

- Read [the product goal](docs/PRODUCT-GOAL.md) for the detailed vision and prospective acceptance standards.
- Resume from the relevant latest dated checkpoint in [the full-workspace handoff](docs/HANDOFF-full-workspace.md). Preserve the full saved prototype scope, including earnings and economic calendars.
- Consult [current decisions](docs/DECISIONS-v1.2.md) before changing source interpretation, financial calculations, answer behavior, persistence, or access. Future goals are not claims that their supporting features already exist.
- Define the client outcome and acceptance evidence for each implementation slice. Distinguish planned, implemented, verified, and deployed behavior in progress records.
- Treat superiority over alternatives as an ambition to evaluate. Make comparative claims only when dated evidence supports the specific audience, workflow, access conditions, and measured advantage.

# Visible goal progress

The user wants an interactive checklist that shows completed work and keeps the
build moving across the full goal. Maintain [the goal progress record](docs/goal-progress.json)
and regenerate [the completion checklist](docs/GOAL-COMPLETION-CHECKLIST.md) and its
interactive view after meaningful changes and at goal-turn checkpoints. Preserve
dated activity, evidence, the next action and concrete dependencies for each item.
Check off verified milestones separately from full-item acceptance; implementation
or a passing subset of tests does not complete a broader requirement.

After two work attempts on the same issue without new evidence, record what was
tried, the unresolved cause and the next useful experiment, then advance the next
independent item. Reassess priorities after each completed slice. Keep material
correctness defects open and preserve their acceptance restrictions while other
independent work proceeds. Do not silently drop difficult scope or replace useful
work with repeated status reports. Show the updated interactive view when reporting
progress; its displayed timestamp must identify the recorded state.
