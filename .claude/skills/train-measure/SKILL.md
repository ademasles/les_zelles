---
name: train-measure
description: Write the brief that has the measuring PC (Remote Control session holding the real tenders) measure a branch on the train DCEs and report numbers only. Use before asking for any measure, diagnosis or app rebuild there.
---

# Measure a change on the real train tenders

Real DCEs, keys and reports live only on the measuring PC (WSL, `~/data/zeal/`). Claude in the cloud never sees them: it sends a brief, the PC session runs it and answers with counts. Keep each brief short and complete: the PC session has no other context.

## Brief template

Fill the `<...>` parts, keep the rules block as is.

```
# Measure <what> (<branch> @ <short sha>)

Rules:
- Train tenders only (~/data/zeal/corpus/train). Never open validation or test folders; validation is scored only with `zeal eval --blind` when the brief says so.
- Never open, read, grep, cat or source any .env file; never print a key.
- Report ids, kinds, counts and scores only. No tender wording in reports or chat.
- No downloads (no ollama pull, no new models). Stop only processes you started, by PID.
- Nothing committed or pushed.
- Long runs: nohup with a log, check it sparsely.

Steps:
1. Code: in the zeal clone, `git fetch origin && git checkout <branch> && git reset --hard origin/<branch>` (head must be <sha>), `uv sync --extra anthropic --extra mcp --extra ocr`.
2. Baseline: same measure on main @ <main sha> unless a report for it already exists: <path>.
3. Measure: <commands, e.g. `uv run zeal eval ~/data/zeal/corpus/train --json ~/data/zeal/runs/<topic>_<branch>.json` then `uv run zeal compare <main>.json <branch>.json`>.
4. <optional: rebuild the app from main @ <sha> (docker compose up --build -d in the clone), check GET /health.>

Report: write ~/data/zeal/corpus/train_<topic>_<YYYY-MM-DD>.md (append a "v2" section on re-measure), then one message: head sha, tests passed, before -> after per measure (right/approx/wrong/missed/extra), crashes, seconds per DCE, and each new wrong as (tender id, field, cause in a few words).
```

## Habits that saved turns
- State the gate up front (what number makes the PR worth merging) so the reply settles it.
- Ask for before and after in the same brief, on the same keys; a key fixed during the measure is reported, then both runs are re-scored.
- One measure in flight per branch; re-measures append to the same report.
- Save the result line (numbers + report path) to project memory in the same turn it arrives.
