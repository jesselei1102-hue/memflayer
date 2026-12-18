---
name: setup-memflayer
description: Set up memflayer in the current folder, so every coding agent opened here shares one Memory, its Skills and a relay of each other's work. Use for /setup-memflayer, when the operator asks to set memflayer up here, or to bring a folder already set up up to date.
---

# Set up memflayer

The folder is the one this session was opened in. Its files stay the operator's: setup adds memflayer's files beside them and refuses, changing nothing, where one of its own names is taken.

1. **Goal.** Ask the operator one question: what is this workspace for? Take their answer in their own words. When Goal.md here already holds a goal, skip the question. When they would rather decide later, go on without one; the agent asks before its first task.

2. **Run setup.** From the folder, run this skill's script with the harness you are: `claude` for Claude Code, `codex` for Codex, `cursor` for Cursor, `antigravity` for Antigravity, `devin` for Devin, and `other` for any other agent. `other` is rules only: you get the Goal, Memory and Skills through `AGENTS.md`, but your sessions are not recorded, so no Trace, Journal or relay comes from you.

   ```
   python3 "<this skill's folder>/scripts/setup.py" . --harness <harness> --goal "<the operator's words>"
   ```

   Leave `--goal` out when there is no goal. On Windows, `py` in place of `python3`. The script chooses: a new folder is made a workspace, one already set up is brought up to date.

3. **Rules file.** Only with `other`: when you load your rules from a file other than `AGENTS.md` (for example `GEMINI.md`), tell the operator that you will not see memflayer's rules until that file points to `AGENTS.md`, and offer to add that one line. Add it only on their yes, keeping their text.

4. **Report.** Tell the operator what the output says, in plain words: what was added, any line marked `fail` or `warn` with its fix, and the goal as written. When it refused, name what is in the way and the fix it printed, and stop there.

5. **Restart.** The rules and hooks load when a session starts: ask the operator to start a new session here. From then on, `./mem` (Windows: `mem.cmd`) runs memflayer's commands, as `AGENTS.md` says.

Done when the output ends with no `fail` line and the operator knows to start a new session.
