# Changelog

## 0.7.7

### Changed

- **`./mem brain board`** now pairs a live Kanban with a task map, an observed merge chart and animated pixel agents. Select a task to see its owner and stage. In narrow terminals, press **Tab** to switch panels.
- Press **a** to see worker assignments, retries and reported subagents under the run that started them. Cards distinguish waiting for checks or a merge from work already in progress.

## 0.7.6

### Added

- **`./mem brain try-auditors`**: each auditor in `tasks.yaml` checks a tiny example with a planted fault before the sprint relies on it, one short run each. Starting a coder warns when its auditor has not passed.
- `tasks.yaml` takes an `effort:` mapping for Claude, Codex and Antigravity, next to `models:`. Cursor has no option for it and takes it in its model name: `<model>[effort=high]`.

### Changed

- **Antigravity auditors may read the coder's folder**, which lies beside the project. The permission is for reading that one folder in that one run (`agy --settings`) and is not saved.
- Setup also runs before a coder starts, so a coder whose sandbox has no network finds its packages. If it fails, the coder is told and still starts.

### Fixed

- Cursor's and Antigravity's verdicts are read from their last message. Their `json` result joins working remarks to the answer, which hid the PASS or FAIL line.
- An auditor that gave no answer is reported as a failed run with the reason. It no longer makes the task a hard case, and the last real audit is kept.
- A coder cannot take a folder that an auditor is reading, and an auditor never reads a folder that holds another task.

## 0.7.5

### Changed

- **`./mem brain board`**: redrew the harness figures at 28 x 22 pixels for terminals of at least 120 x 30. Each harness has a shaded body and wears or holds something for its job (headphones and laptop, hat and magnifier, beanie and mug, broken laptop, nightcap, sunglasses), over a dithered night landscape. Smaller terminals and the open detail view keep the small figures.

## 0.7.4

### Added

- **Brain mode model selection**: `tasks.yaml` now supports a top-level `models:` mapping per harness and optional per-task `coder_model` / `auditor_model` overrides, and `./mem brain start` accepts `--model <id>`. Passes `--model` to `claude`, `codex exec`, `cursor-agent`, and `agy`, records the chosen model in run files, surfaces it in `status` / `wait` / `result` / `board`, and updates the `brain` skill to confirm model choices with the operator before starting workers.

### Changed

- **`./mem brain board`**: translated all terminal board UI labels, status strings, evidence sections, key hints, and help copy to English, and aligned task goal columns with consistent ID spacing.

## 0.7.3

### Added

- **`./mem brain board`**: a read-only interactive terminal board for brain mode. Shows four animated pixel harness desks (Claude, Codex, Cursor, Antigravity), a filterable task list, a four-step task pipeline, and a scrollable evidence view reading `tasks.yaml`, `tasks-state.json`, `runs/`, `gate/`, `audits/`, and normalized token usage from `memory/traces/`. Supports dark and light themes (`t` / `--light`), live disk refresh (`r` / `--refresh`), keyboard and mouse navigation, compact `80x24` terminals, and plain-text `--dump` fallback.

## 0.7.2

### Fixed

- `./mem` no longer remembers a Python from uv's temporary cache (`uv run --with`, `uvx`), which `uv cache prune` removes. It still uses that Python for the run. A workspace that remembered one picks a lasting Python on its next command.

## 0.7.1

### Fixed

- Brain mode binds the audit and gate to the same commit and checks the destination branch. Re-run the gate and audit for pending tasks approved before this update.
- Coder folders stay reserved until their gate runs. Each new sprint gets its own merge worktree. Tracked hook settings work in coder folders, and token totals and Cursor sessions stay separate across sprints.
- Workers can read Memory and propose changes. They cannot directly activate links or retire Facts.
- Claude setup checks the Brain skill path before writing. Only recognized former AgentZero launchers are migrated.
- Workspace upgrades check existing package ownership and stop before replacing project files. Hook updates keep custom scripts with similar names. Strict preflight reports disabled Antigravity recording.
- Concurrent Memory proposals keep distinct Facts, Episodes and graph entities. Each batch of in-place renames has its own undo map, including partial changes after a script error.
- Knowledge accepts UTF-8 text across sample boundaries and validates imports before copying. Skill confirmation checks the previous version before activating its replacement.

## 0.7.0

### Added

- **Brain mode, slice 1.** One agent, the brain, plans a sprint and sends its tasks to workers on other harnesses: a coder writes the change in a folder of its own, a gate runs the setup and tests without model tokens, an auditor on another harness reads the change against acceptance checks written before any coding, and the brain merges what passed into the sprint branch `brain/<topic>`. Commands: `./mem brain start-sprint | roster | start | wait | gate | status | result | stop | merge`; the procedure is `skills/builtin/brain.md` (`/brain` in Claude Code). Workers run in the background, in fixed worktrees beside the target repo (`<repo>.brain/<harness>-coder`), and record into the main workspace's one Journal and Memory through a `.memflayer-main` pointer. Their sessions are marked automatic: they never become your Facts and never show as your previous work. A worker out of usage hands its branch to the backup harness. For Codex workers, you trust and approve the hooks once per target repo (`codex` in a worker folder, then `/hooks`); `start` warns until you have. Nothing pushes, and nothing touches your main branch; the last merge prints the command for you to run.
- **`./mem memory review --confirm <id> --by brain`** records that the brain confirmed an item; `review --confirmed-by brain` lists them for you to check.

### Fixed

- **Parallel proposals no longer lose entries.** Two Facts proposed at once could pick the same file name and one overwrote the other (2 of 8 lost in a test). A new Fact now claims its name in one step, and every Memory write is whole.
- **`./mem journal list` says `error` for a session whose last turn ended in an error**, such as a harness out of usage, instead of `finished`.
- **`./mem journal list` shows what you typed**, not the Codex app's wrapper around it (`# Selected text:`, `# Files mentioned by the user:`, `# Response annotations:`). The relay still passes the whole message.
- **The lint no longer calls Facts about different things "resembling"** when they name different codes or numbers: "XCS236 Module 5" and "XCS229 Module 3" used to score as the same.
- **The Codex app's computer control (`cua_repl`) no longer counts as work**, so unrelated runs that used it are not grouped into one task class with a Skill offered for it.

## 0.6.4

### Fixed

- **Claude Code hooks no longer depend on `$CLAUDE_PROJECT_DIR`.** Under PowerShell/cmd that variable expands to empty, so the wired command became `C:\.claude\hooks\write-trace.py` and the harness blocked the session ("Hook blocked… can't open file"). The Claude adapter now uses the same cwd walk-up launcher as Codex. Run `memflayer materialize --harness claude` to rewire an existing workspace.

## 0.6.3

### Added

- **`npx memflayer` offers to add the setup skill to your agents.** Its first choice is now: set up this folder, or add `/setup-memflayer` to your agents (it runs `npx skills add jesselei1102-hue/memflayer -g`), so any folder can be set up later from a session opened there.

### Changed

- **Setup refuses the home folder and the root of the disk**, writing nothing. A new terminal opens at home, so `npx memflayer` there made the home folder a workspace; it now offers only the skill there.
- **The README installs the skill with `-g`**, so it reaches every folder, not only the current one.

## 0.6.2

### Fixed

- **The `npx memflayer` list no longer repeats itself.** A line wider than the terminal wrapped onto two rows, so each key press redrew the list below the last copy. Each line is now cut to the terminal's width, and the rules-only note is printed once above the list.

## 0.6.1

### Added

- **Any other agent, rules only: `--harness other`.** It writes `AGENTS.md` and no hooks, so an agent memflayer has no hook adapter for still gets the Goal, Memory and Skills; its sessions are not recorded. The setup skill uses it in any agent but the four, and the `npx memflayer` list ends with it.

## 0.6.0

The first release as **memflayer**. Before this the project was called AgentRoot, and AgentZero before that.

### Added

- **memflayer is a plugin** for Claude Code, Codex and Cursor, with an Agent Plugins manifest beside theirs. It brings one skill, `setup-memflayer`: it asks what the workspace is for, makes the folder a workspace for the agent it runs in, and brings a folder already set up up to date.
- **`npx memflayer`**: an npm package that carries the runtime. Run with no arguments at a terminal, it lists the four agents memflayer supports, ticks the ones on this machine, asks the goal, and sets the folder up for each one ticked. With arguments it runs any `memflayer` command. It needs Python 3.11+ with PyYAML, as before.
- **`npx skills add jesselei1102-hue/memflayer`** installs the setup skill on its own; the skill then runs `npx memflayer` of the same version.
- **`memflayer setup [folder] --harness <name> [--goal "…"]`** runs `init` for a new folder and `materialize` for a workspace, so the caller need not know which one fits.

### Changed

- **The command is `memflayer`, and the launcher is `./mem`** (`mem.cmd` on Windows). Every command a workspace runs is now `./mem memory …`, `./mem knowledge …`, `./mem skills …`.
- **The generated blocks are marked `memflayer:start` and `memflayer:end`**, a copy made aside ends in `.before-memflayer`, and the hook sets `MEMFLAYER_HARNESS`.

### Upgrading a workspace from AgentRoot

Run `memflayer materialize <folder> --harness <name>`, or `setup-memflayer` in the folder. It upgrades in place:

- a block between the old `agentroot:start` and `agentroot:end` markers is rewritten between the new ones;
- the version stamp written under the old key is read;
- `./a0` and `a0.cmd`, where present, are left as short scripts that pass on to `./mem`, so a session started before the upgrade still runs;
- an Antigravity hook spec named `agentroot` is folded into the one named `memflayer`.
