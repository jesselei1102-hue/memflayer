# Operator checklist

**Daily path:** open this folder → give work in plain language → correct project facts → optionally confirm procedures. **First-time setup** asks what this workspace is for and writes it into `Goal.md`. This file is **implementer fallback** only.

Portable memflayer workspace. Domain-agnostic: this folder is **not** tied to any one industry. What the assistant is for lives in `Goal.md`.

1. Open this directory as the workspace in your agent harness (for Cursor: local Agent Chat; Cloud Agent hooks are out of v1). Cursor, Codex, Claude Code, Antigravity and Devin each have an adapter; `memflayer materialize --harness <name>` refreshes one.
2. Ensure `Goal.md` says what this workspace is for: who the work is for, what it should produce, which standard rules when sources disagree. `memflayer init --goal "…"` writes it; if it still says `(not set)`, the agent asks before its first task. Keep steps to follow out of it: they become Skills.
3. Optionally give the agent reference material (standards, regulations, templates, an index). It declares each one with `./mem knowledge add` into `knowledge.yaml` (`docs` | `index` | `raw`); `./mem knowledge list` shows what is declared and whether it is reachable. Material that needs preparing (`raw`, e.g. PDFs to clause-by-clause YAML) is prepared only after you agree to how, into `knowledge/`. If Knowledge is missing, the agent may self-study from the Goal and must mark those conclusions `proposed`.
4. Optionally install domain MCP tools yourself (e.g. from [MCP World](https://www.mcpworld.com/en) or the [official MCP Registry](https://registry.modelcontextprotocol.io/)). memflayer does not bundle Tools. MCP is an accelerator, not required.
5. **Optional — scored improvement only:** if this Goal needs measurable runs, pin a fixed sample into `audit/answer_key.yaml`, sign every row, then score outside the agent into `memory/scores/<run-id>.yaml`. Versioned evidence is that Score plus `audit/runs/<run-id>.yaml`. Skip this entire step for ordinary collaboration.
6. Human-readable deliverables the operator asks to keep on disk go under `work/`, one folder per topic. The scripts and checks the agent used to make them stay in that folder's `_agent/`, so the topic folder holds only what you read. Not Memory, not Skills.
7. Project facts the operator (or a confirmed agent draft) should remember go in `memory/*.yaml` as one-sentence Facts — not JSON archives, not reports. Episodes: `memory/episodes/*.yaml`.
8. **Seeing what the assistant can already do is a command:** `./mem skills list` shows the procedures you confirmed and the built-in capabilities, each with one sentence saying when it applies.
9. **Checking that Memory and Skills still hang together is a command too.** `./mem memory lint` reports dangling references and items that may have stopped earning their place; `--strict` exits non-zero on the defects, for CI.
10. **Confirming what the agent proposed is a command, not a file edit.** `./mem memory review` lists everything waiting across Facts, Episodes, graph entities/edges and Skills; `--confirm <id>` keeps one, `--reject <id>` retires it. Nothing is ever deleted, and nothing is confirmed without being named.

**Trace gate (Cursor):** hooks only write a Trace when the run included at least one MCP call. Generated Traces under `memory/traces/` stay local (gitignored).

**Trace writer:** hooks call the memflayer `traces` package, which `adapter init` copies into this workspace's `src/` (stamped in `src/VERSION.yaml`). It needs `pyyaml` in whatever interpreter the hooks use — `memflayer preflight` checks that and names the command to run if it is missing.

**Token usage:** each Trace records the run's tokens and quota share (`usage`), read from the harness's own log. Traces written before that have none; add it once with `memflayer backfill-usage <this folder>` (`--dry-run` first shows what it would write). It only adds a missing `usage`, so a rerun changes nothing.

Commands here use `python3`; on Windows use `python`. To bring this workspace up to the installed memflayer (after `uv tool upgrade memflayer`), run from this folder:

```
memflayer materialize --harness <name>
```
