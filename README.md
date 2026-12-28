
# memflayer

**English** | [简体中文](./README.zh-CN.md)

[![checks](https://github.com/jesselei1102-hue/memflayer/actions/workflows/checks.yml/badge.svg)](https://github.com/jesselei1102-hue/memflayer/actions/workflows/checks.yml)

MIT · Works with Cursor, Codex, Claude Code, and Antigravity

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/hero-dark.gif">
    <img src="docs/assets/hero-light.gif" width="560" alt="A hub with eight tiles around it: one memory, shared by every agent you open">
  </picture>
</p>

memflayer makes an AI assistant **remember your project** and **reuse ways of working you approved** — without building a new agent product.

It uses harness hooks to record every session into your project folder, and the rules file each agent reads at the start (`AGENTS.md` or `CLAUDE.md`) has it load that folder's Memory and Skills, so any agent you open there starts from what the last one knew.

You keep using the chat tool you already have. memflayer is a folder of conventions plus a thin adapter: open the folder, talk in plain language, correct facts when something is wrong, and say yes or no when the assistant offers something to keep.

Switch tools in the middle of a task: when Codex runs out of quota, open Claude Code, Cursor, or Antigravity in the same folder and say "continue". The next agent sees what the last one asked, did and left, and picks up from there.

## What it looks like

See this quick demo for cross agent memory sharing:

https://github.com/user-attachments/assets/85d1b45f-08bf-4687-be1c-5b5e114edf23


See the quick demo for the brain mode:

https://github.com/user-attachments/assets/4acf693f-64bd-4803-b235-4464ab9ca910



## Quick start

Requires Python 3.11+ with PyYAML (`python3 -m pip install pyyaml`).

**With npm.** Make a folder for the work, go into it, and run memflayer there. For example, a workspace for building a small design tool:

```bash
mkdir ~/palette-tool && cd ~/palette-tool
npx memflayer
```

It asks three questions. Here, Claude Code and Codex are on this machine, so they are already ticked, and Enter accepts them:

```text
> Set up this folder: ~/palette-tool
  Add /setup-memflayer to your agents, to set up any folder from a session
  Quit

Which agents will you open here? (arrows, space to tick, a for all, enter)
> [x] Claude Code
  [x] Codex
  [ ] Cursor  (not found here)
  [ ] Antigravity  (not found here)
  [ ] Other agent (rules only)

What is this workspace for? (Enter to decide later) Build a web app that makes a color palette from a photo

== Claude Code
preflight ~/palette-tool
  [ok  ] hook round trip: probe event sequence produced a Trace (claude)
  ...
== Codex
  ...
Done. Start a new session here in each of: Claude Code, Codex, so the rules load.
```

`~/palette-tool` now holds the goal you gave (`Goal.md`), the rules every agent reads (`AGENTS.md`, and `CLAUDE.md` for Claude Code), the Memory (`memory/`), and `./mem`. Start your agent there:

```bash
cd ~/palette-tool && claude      # or: codex
```

Tell it something once, such as "use pnpm, not npm", and Codex knows it in the next session too. When Claude Code runs out of quota mid-task, open Codex in `~/palette-tool` and say "continue".

- **Other agents.** The last entry, *Other agent (rules only)*, is for any agent that reads `AGENTS.md`: the goal, Memory and Skills work there, but its sessions are not recorded.
- **Later.** Run `npx memflayer` in the folder again to add an agent or bring the folder up to date.
- **No folder yet?** Choose *Add /setup-memflayer to your agents*. It runs the skill install below, so you can set up any folder later from a session opened there. memflayer will not set up your home folder or the root of the disk, so in those it offers only this choice.

**As a skill.** Install it once, for every folder:

```bash
npx skills add jesselei1102-hue/memflayer -g
```

It installs the `setup-memflayer` skill into the agents you pick. Then open a session in any folder and run `/setup-memflayer` (or say "set up memflayer here"): the agent asks what the workspace is for and sets up the folder the session is open in. Without `-g`, the skill goes into the current folder only. Any agent works. In Claude Code, Codex, Cursor and Antigravity, memflayer also records each session through hooks, so the next agent can continue from it. Any other agent gets the rules only: the Goal, Memory and Skills work through `AGENTS.md`, but its sessions are not recorded. The skill fetches the runtime with `npx`, so it needs Node.js.

**As a plugin.** Add it to your agent, open the folder you want to work in, and run the setup skill there:

```text
Claude Code   /plugin marketplace add jesselei1102-hue/memflayer
              /plugin install memflayer@memflayer
Codex         codex plugin marketplace add jesselei1102-hue/memflayer
              codex plugin add memflayer@memflayer
Cursor        add the plugin from this repository's URL
```

Then, in the folder: `/setup-memflayer` (or ask "set up memflayer here"). It asks what the workspace is for, writes your answer into `Goal.md`, and wires the hooks for the agent you run it in. Run it again in another agent to wire that one too. Then start a new session, so the hooks load.

**As a command.** The same setup without a plugin (`pipx install` works the same as `uv tool install`):

```bash
uv tool install git+https://github.com/jesselei1102-hue/memflayer
memflayer setup ~/my-workspace --harness claude --goal "what it is for"
```

`--harness` is `claude`, `codex`, `cursor`, `antigravity`, or `other` (any other agent that reads `AGENTS.md`: rules only, sessions not recorded). Codex, Cursor, and Antigravity read the generated `AGENTS.md`; Claude Code reads it through `CLAUDE.md`. `setup` makes a new folder a workspace (`memflayer init`) and brings one already set up up to date (`memflayer materialize`). Every run ends with a **preflight** that checks the workspace can actually run, and names the command for anything missing (`memflayer preflight <dir>` anytime).

To refresh a workspace for every harness after an upgrade: `memflayer materialize <dir> --harness all`.

Your Goal, Memory, `work/` and learned Skills are never overwritten. Setup also works in a folder that already holds a project: it adds a marked block to your `AGENTS.md`, `CLAUDE.md` and `.gitignore`, keeps your own hooks, and stops without writing anything if another of your files is in the way. A workspace from AgentRoot, this project's earlier name, upgrades in place; see the [CHANGELOG](./CHANGELOG.md).

From a checkout of this repo, `python3 -m pip install -e .` installs the same `memflayer` command; `PYTHONPATH=src python3 -m adapter <command>` runs it without installing. On Windows, use `python` or `py` for `python3`, and `mem.cmd` for `./mem`.

Then open the workspace folder in your tool and start working. Day to day:

1. Give tasks in plain language.
2. State project facts in plain language ("we use millimetres", "the client is X"). The assistant records them and tells you what it wrote. Say "forget that" to withdraw one.
3. When something is waiting for your judgment, `./mem memory review` lists it as sentences; `--confirm <id>` or `--reject <id>` answers. The assistant also offers what is waiting at the start and end of a run.
4. Hand over reference material (standards, regulations, templates) and the assistant declares it so later chats can use it; `./mem knowledge list` shows what it has.
5. See what procedures already exist: `./mem skills list`.
6. See what each run did and cost: `./mem traces list` shows recent runs with their tokens (and, for Codex, the share of quota used); `./mem traces chart` draws daily tokens and runs as one HTML page. Both count runs only: plain questions and answers are not in them, so they are not your whole usage.
7. See what each agent was asked and left: `./mem journal list`, then `./mem journal show <session>`. This is what the next agent picks up from when you say "continue".

`./mem help` lists every command, one line each.

If a session is not being recorded (a hook the harness has not trusted, or one that fails), the hot set warns and the assistant tells you how to fix it.

## Brain mode

With more than one agent set up in a workspace, one of them can run a sprint across the others. Say `/brain` in Claude Code, or "start brain mode" in any agent, and describe the work.

<p align="center">
  <img src="docs/assets/brain-board.gif" width="860" alt="Terminal software factory with task map, pixel agents, Kanban and worker assignments">
</p>

Run `./mem brain board` in a second terminal to follow the sprint. The read-only board opens on the newest sprint. From 110 columns, the task map and animated pixel agents sit beside **Todo → In progress → Done**. In a narrower terminal, press **Tab** to switch between panels. The animation above uses a sample sprint.

- Use **← →** to change columns, **↑ ↓** to select a task, **b** to jump to blocked work and **f** to filter. Press **Enter** for checks, run history and failure details.
- Each card identifies the owner and stage. Waiting for a gate, reviewing code, being ready to merge and actually merging have separate labels. Select a card or a square in the map to focus its workstation.
- Press **a** or start with `./mem brain board --agents` to inspect each assignment, retry and reported subagent under its parent run.
- **Space** pauses the display and automatic refresh. **r** reloads once. Press **?** for help or **q** to quit. Use `--sprint <topic>` for a specific sprint and `--dump` for one plain-text frame.

The totals and task map cover the entire sprint, even while filtering cards. The subagent count includes finished children. The three-minute chart counts tasks the open board observed moving from in progress to merged. The merged total includes earlier completions.

Subagent details depend on worker hooks. The sprint keeps the reported child ID, name, status and first line of the assignment in `_sprint/runs/<run>.children.jsonl`. A missing event leaves a gap. Older sprints still show the tasks and runs they recorded.

1. **Plan.** The agent you are talking to, the brain, writes a plan and a task list. Each task gets acceptance checks written before any coding, a coder, an auditor on a different agent, and a backup. Nothing runs until you say yes.
2. **Code.** Each coder works in the background, in a folder of its own beside your repo (`<repo>.brain/<agent>-coder`), on its own branch.
3. **Gate.** When a coder finishes, memflayer runs the setup and tests itself, without spending model tokens.
4. **Audit.** An auditor on another agent reads the change against the acceptance checks. A failure goes back to the coder with what to fix; two failures come back to the brain.
5. **Merge.** What passed merges into the sprint branch `brain/<topic>`. When every task is in, the brain gives you the command that takes the sprint into your main branch.

You talk only to the brain. A coder that runs out of usage hands its branch to the backup agent. Workers record into the same Journal and Memory as the brain, but their sessions are marked automatic: they never become your Facts. What a worker proposes waits for confirmation; the brain may confirm some of it, and `./mem memory review --confirmed-by brain` lists those for you to check. Nothing is pushed, and your main branch is never touched.

`./mem brain status` shows every task and the tokens each agent used; `./mem brain stop` stops the workers. `./mem brain try-auditors` lets each auditor check a tiny example first, so you know before the sprint which ones work. The full procedure is `skills/builtin/brain.md` in your workspace.

## Why it exists

Most agent chats forget everything between sessions. Prompt dumps and hand-edited YAML try to fix that, and usually become someone else's maintenance burden.

memflayer separates three things operators actually care about:

| You care about | memflayer stores it as |
|----------------|------------------------|
| What's true about *this* project | **Memory** — short one-sentence facts |
| How we usually do *this kind of* work | **Skills** — procedures, only after you confirm |
| What the workspace is for | **Goal** — what it is for and the lens to work through it with, asked at setup; not a step-by-step manual |

Nothing becomes a kept procedure without your confirmation. Guesswork stays *proposed* until you accept it.

## Is it for you?

**Yes, if you're an agent operator**: you give work in plain language, judge results, correct project facts, and approve (or reject) reusable procedures. You do **not** need MCP tools or scoring to get value — those are optional upgrades. Collaboration-only use (paste exports, walk a checklist together, draft reports) is a first-class path.

**What it's not:**

- **Not a new agent runtime.** The LLM loop stays in Cursor / Codex / Claude Code / Antigravity.
- **Not an SDK-first product.** Files and chat are the surface; programmers can dig into `src/`, operators don't have to.

## What's in a workspace

```text
System.md          # portable operating rules (source of truth)
Goal.md            # what this workspace is for (asked at setup)
knowledge.yaml     # optional pointers to docs / indexes
knowledge/         # reference material the assistant prepared for you (e.g. clauses as YAML)
skills/builtin/    # Research, Analyze, Brainstorm, Report, Brain
skills/            # procedures you confirmed
memory/            # Facts, optional graph, episodes, scores, traces, journal (traces and journal stay local)
work/              # reports and notes you asked to keep
audit/             # optional Answer key for scored runs
src/               # the runtime the commands above run; copied by init, not for editing
AGENTS.md, CLAUDE.md, .agents/, .claude/, .cursor/, .codex/   # generated from System.md for your tool
OPERATOR.md        # implementer checklist when something breaks
```

`adapter init` does **not** copy another project's Memory, learned Skills, Scores, or Answer keys.

## How capability stacks

You can climb these without changing products. Missing a level only weakens that level.

| Level | What turns on |
|-------|----------------|
| Builtins + `work/` | Research / Analyze / Brainstorm / Report out of the box |
| Memory | Project facts persist across sessions |
| Confirmed Skills | Repeatable procedures you explicitly approved |
| MCP tools | Optional live tools; re-discovered each run |
| Trace + Score | Optional measurable loop: score each run against an **Answer key** (a signed list of known-correct results) |

## Learning loop (short)

1. **Discover** — Goal, Knowledge, Memory hot set, currently connected tools
2. **Execute** — matching confirmed Skill, else a builtin
3. **Remember** — operator-stated facts go active immediately; inferred items stay proposed
4. **Confirm** — `memory review` is the gate; nothing auto-activates a Skill
5. **Reuse** — next time, load Memory and the Skill; re-bind tools from what's connected *now*

On measurable (scored) work, a later run that scores lower returns the Skill to proposed.

## Repo layout

| Path | Purpose |
|------|---------|
| `template/` | Every file a workspace gets: what `init` copies and `materialize` refreshes |
| `src/` | `adapter`, `brain`, `journal`, `knowledge`, `memory`, `skills`, `score`, `traces`; copied to `template/src` by `adapter sync-template` |
| `plugin/skills/` | The plugin's `setup-memflayer` skill |
| `plugin.json`, `.claude-plugin/`, `.codex-plugin/`, `.cursor-plugin/`, `.agents/plugins/` | Plugin manifests and marketplaces |
| `tests/` | Tests |

## Design principles

1. **Convention over runtime** — adapt onto existing harnesses; don't own the agent loop.
2. **Confirm before keep** — proposed until you say yes; reuse must not quietly degrade.
3. **Operator-visible files** — flat YAML/Markdown you can audit; no hidden control plane.
4. **Domain-agnostic core** — first proof ≠ product boundary.
5. **Tiers degrade independently** — no MCP and no Score still leave builtins + Memory useful.

## Dig deeper

| Doc | When to open it |
|-----|-----------------|
| [OPERATOR.md](./template/OPERATOR.md) | Setup / troubleshooting checklist |
| [CHANGELOG.md](./CHANGELOG.md) | What changed in each release |

## License

MIT — see [LICENSE](./LICENSE).
