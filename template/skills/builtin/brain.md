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
  - `models` (top-level mapping in `tasks.yaml`, e.g. `codex: gpt-5.3-codex`, `cursor: auto`, `antigravity: gemini-4-neon-high`, `claude: sonnet`): the model each harness runs; omit a harness (or leave it empty) to use its CLI default. A task may override with `coder_model` or `auditor_model`.
  - `effort` (top-level mapping, e.g. `claude: high`, `codex: medium`): how hard each harness's model thinks; omit a harness to use its CLI default. Not for Cursor: it takes the effort in its model name, `cursor: '<model>[effort=high]'` under `models`.
  - Set `setup` (for example `uv sync`) and `test` (for example `uv run pytest -q`) for the sprint; a task may override `test`.
- Resource planning: say which harness does what, the backups, and roughly how many runs. `./mem brain roster` shows the harnesses again at any time. Confirm with the operator which model each harness should use (or whether to keep the harness default) and record the choice in `tasks.yaml` (`agy models` and `cursor-agent models` list available ids if needed). Whether there is enough usage is the operator's call; ask.
- Show the plan and get the operator's yes. Then leave plan mode. If an auditor is Antigravity, say that its runs may read the coder's folder beside the project: reading only, that one folder, nothing saved in its settings.
- Before the first start, run `./mem brain try-auditors`: each auditor in `tasks.yaml` checks a tiny example with a planted fault, one short run each. Replace an auditor that is not ready, or tell the operator what it needs. Run it again when you change an auditor, its model or its effort.
- If a start warns that Codex needs trust or hooks, tell the operator to run `codex` once in the worker folder it names, trust it, and approve the hooks with `/hooks`. Codex keeps both for the target repo, so this is once per target repo.
- `start-sprint` hides the worker folders' wiring files (AGENTS.md, CLAUDE.md, `.claude/`, `.codex/`, …) in the target repo's `.git/info/exclude`, under a marked comment; tell the operator, since the same paths are then hidden in their own checkout too.

## 2. Run the loop

- `./mem brain start <task> --role coder` starts a coder in its own folder, in the background (pass `--model <id>` to override the model for that run).
- `./mem brain wait` returns when a run ends. It runs the gate (setup and tests, no model tokens) after a coder finishes, and reads the verdict after an auditor finishes. It says the next step. Give your shell tool a time limit longer than `--timeout` (default 240 s) plus the gate's setup and tests; if the tool still cuts it off, run `./mem brain gate <task>` yourself.
- After a gate pass: `./mem brain start <task> --role auditor`.
- After a gate or audit failure: read `./mem brain result <task>`, then send the task back with what to fix: `./mem brain start <task> --role coder --note "<what to fix>"`. The coder's prompt also names the gate result and the audit.
- An auditor that gave no answer is a failed run, not a failure of the task: start the auditor again, or another one with `--harness <another>`.
- A coder cannot take a folder while an auditor reads it; follow the audit with `wait` first.
- Out of usage: start the backup (`--harness <backup>`). The new coder continues on the same task branch from what the first one left. A coder that is still running must be stopped first (`./mem brain stop <task>`).
- Two failures make a task a hard case. Look at it yourself: fix the plan, the acceptance checks, or the code, or ask the operator. `--force` sends it to a worker again.
- After an audit PASS: `./mem brain merge <task>`. Only the commit the gate tested merges; a branch that moved after its gate needs the gate and the audit again. A conflict goes back to the coder with `--note "merge brain/<slug> into your branch and resolve the conflicts"`.
- `./mem brain status` shows every task and the tokens per harness. `./mem brain board` opens a read-only interactive terminal view for the operator. `./mem brain stop [task]` stops runs.

## 3. Memory

- Workers `propose`; they never confirm (`review --confirm` and `remember` refuse inside a worker run). You may confirm a worker's proposal with `./mem memory review --confirm <id> --by brain` when `Goal.md` and your conversation with the operator support it. Each such item records that the brain confirmed it; the operator lists them with `./mem memory review --confirmed-by brain`.
- Auditors never write Memory.
- Keep every decision in the sprint folder (`plan.md`, `tasks.yaml`), so another harness can continue as the brain.

## 4. Finish

- When every task is merged, `merge` prints the command that takes the sprint into the main branch. Give it to the operator; never run it, and never push.
- Report: what changed, what each audit said, the hard cases and what you did, and the tokens per harness from `status`.
- Ask the operator whether to keep `work/<slug>/_sprint/` as the record or remove it.
