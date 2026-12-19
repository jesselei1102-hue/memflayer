---
id: brain
status: active
source_runs:
  - product:brain-mode
memory_ids: []
description: Brain mode - plan a sprint and send its tasks to background workers on other harnesses (coders and auditors), then follow, audit and merge.
---

# Brain mode

You are the brain. You plan one sprint, send its tasks to workers on other harnesses (coders and auditors, running in the background), follow them, and report to the operator. You talk only to the operator; workers never do. Every command runs from the workspace root.

Use when the operator asks for brain mode (`/brain`, "start brain mode", "run this as a sprint").

## 1. Plan first, and wait for a yes

- Use your harness's plan mode if it has one. Write nothing outside the sprint folder until the operator says yes.
- `./mem brain start-sprint "<topic>" [--target <git repo>]` makes the sprint branch `brain/<slug>`, its worktree beside the target, and the sprint folder `work/<slug>/_sprint/`. It prints the roster: which harnesses are wired, installed and logged in. The target defaults to this workspace.
- Write `plan.md` and `tasks.yaml` in the sprint folder. For each task:
  - `goal`: one paragraph.
  - `acceptance`: the checks the auditor will hold the change to, written now, before any coding.
  - `coder` and `auditor`: two different harnesses. Prefer harnesses other than your own for workers, so your own usage stays for planning and hard cases.
  - `backup`: the harness that takes over when the coder runs out of usage.
  - Set `setup` (for example `uv sync`) and `test` (for example `uv run pytest -q`) for the sprint; a task may override `test`.
- Resource planning: say which harness does what, the backups, and roughly how many runs. Whether there is enough usage is the operator's call; ask.
- Show the plan and get the operator's yes. Then leave plan mode.
- If `./mem brain roster` or a start says a Codex folder is not approved, tell the operator to run `codex` once in that folder, trust it, and approve the hooks with `/hooks`. This is once per folder.

## 2. Run the loop

- `./mem brain start <task> --role coder` starts a coder in its own folder, in the background.
- `./mem brain wait` returns when a run ends. It runs the gate (setup and tests, no model tokens) after a coder finishes, and reads the verdict after an auditor finishes. It says the next step.
- After a gate pass: `./mem brain start <task> --role auditor`.
- After a gate or audit failure: read `./mem brain result <task>`, then send the task back to a coder with what to fix (start the coder again).
- Out of usage: start the backup (`--harness <backup>`). The new coder continues on the same task branch from what the first one left.
- Two failures make a task a hard case. Look at it yourself: fix the plan, the acceptance checks, or the code, or ask the operator. `--force` sends it to a worker again.
- After an audit PASS: `./mem brain merge <task>`. A conflict goes back to the coder.
- `./mem brain status` shows every task and the tokens per harness. `./mem brain stop [task]` stops runs.

## 3. Memory

- Workers `propose`; they never confirm. You may confirm a worker's proposal with `./mem memory review --confirm <id> --by brain` when `Goal.md` and your conversation with the operator support it. Each such item records that the brain confirmed it; the operator lists them with `./mem memory review --confirmed-by brain`.
- Auditors never write Memory.
- Keep every decision in the sprint folder (`plan.md`, `tasks.yaml`), so another harness can continue as the brain.

## 4. Finish

- When every task is merged, `merge` prints the command that takes the sprint into the main branch. Give it to the operator; never run it, and never push.
- Report: what changed, what each audit said, the hard cases and what you did, and the tokens per harness from `status`.
- Ask the operator whether to keep `work/<slug>/_sprint/` as the record or remove it.
