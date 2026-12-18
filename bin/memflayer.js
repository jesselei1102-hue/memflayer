#!/usr/bin/env node
// memflayer from npm: runs the Python runtime this package carries.
//
//   npx memflayer                      set up this folder, or add the setup skill to your agents
//   npx memflayer setup . --harness claude --goal "..."
//   npx memflayer <any memflayer command>
//
// The runtime is Python (3.11+ with PyYAML); this file only finds that Python and,
// with no arguments at a terminal, asks which agents to set the folder up for.
"use strict";

const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const readline = require("node:readline");

const ROOT = path.resolve(__dirname, "..");
const PROBE = "import sys, yaml; sys.exit(sys.version_info < (3, 11))";
const VERSION_ONLY = "import sys; sys.exit(sys.version_info < (3, 11))";

const HARNESSES = [
  { id: "claude", name: "Claude Code", home: [".claude"] },
  { id: "codex", name: "Codex", home: [".codex"] },
  { id: "cursor", name: "Cursor", home: [".cursor"] },
  { id: "antigravity", name: "Antigravity", home: [".gemini", "antigravity"] },
  { id: "devin", name: "Devin", home: [".config", "devin"] },
  // Any agent without a hook adapter: AGENTS.md only, so its sessions are not recorded.
  { id: "other", name: "Other agent (rules only)", rulesOnly: true },
];

function candidates() {
  const list = [];
  if (process.env.MEMFLAYER_PYTHON) list.push([process.env.MEMFLAYER_PYTHON]);
  list.push(["python3"], ["python"]);
  if (process.platform === "win32") list.push(["py", "-3"]);
  for (const p of ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"]) {
    list.push([p]);
  }
  return list;
}

function runs(command, code) {
  const [exe, ...pre] = command;
  const done = spawnSync(exe, [...pre, "-c", code], { stdio: "ignore" });
  return !done.error && done.status === 0;
}

function findPython() {
  let withoutYaml = null;
  for (const command of candidates()) {
    if (runs(command, PROBE)) return { python: command };
    if (!withoutYaml && runs(command, VERSION_ONLY)) withoutYaml = command;
  }
  return { python: null, withoutYaml };
}

function pythonOrExit() {
  const found = findPython();
  if (found.python) return found.python;
  if (found.withoutYaml) {
    const shown = found.withoutYaml.join(" ");
    process.stderr.write(
      `memflayer needs PyYAML, and ${shown} has none.\n` +
        `Fix: ${shown} -m pip install --user pyyaml, then run this again.\n`
    );
  } else {
    process.stderr.write(
      "memflayer needs Python 3.11 or later with PyYAML, and none was found.\n" +
        "Fix: install Python 3.11+ (python.org or your package manager), then\n" +
        "python3 -m pip install --user pyyaml, and run this again.\n" +
        "To name a Python, set MEMFLAYER_PYTHON to its path.\n"
    );
  }
  process.exit(2);
}

function restoreTemplateGitignore() {
  // npm never ships a file named .gitignore, so prepack saved the template's under
  // another name; put it back, or a workspace set up from npm gets no ignore rules.
  const target = path.join(ROOT, "template", ".gitignore");
  const saved = path.join(__dirname, "template.gitignore");
  if (fs.existsSync(target) || !fs.existsSync(saved)) return;
  try {
    fs.copyFileSync(saved, target);
  } catch (error) {
    process.stderr.write(
      `note: could not write ${target} (${error.code}); a new workspace gets no .gitignore.\n`
    );
  }
}

function runAdapter(python, args) {
  const [exe, ...pre] = python;
  const env = { ...process.env, PYTHONPATH: path.join(ROOT, "src") };
  const done = spawnSync(exe, [...pre, "-m", "adapter", ...args], { stdio: "inherit", env });
  if (done.error) throw done.error;
  return done.status === null ? 1 : done.status;
}

function present(harness) {
  if (!harness.home) return false;
  return fs.existsSync(path.join(os.homedir(), ...harness.home));
}

function goalIsSet(folder) {
  for (const name of ["Goal.md", "Role.md"]) {
    const file = path.join(folder, name);
    if (!fs.existsSync(file)) continue;
    if (name === "Role.md") return true;
    const lines = fs.readFileSync(file, "utf8").split(/\r?\n/).map((line) => line.trim());
    return !lines.includes("(not set)");
  }
  return false;
}

function pick(items) {
  // A checkbox list: arrows move, space ticks, a ticks all, enter confirms.
  return new Promise((resolve) => {
    let at = 0;
    const out = process.stdout;
    // Each line is cut to the terminal's width: a line that wrapped took two rows,
    // so moving up one row per item left a copy of the list behind on every key.
    const draw = (first) => {
      const width = Math.max((out.columns || 80) - 1, 20);
      if (!first) out.write(`\x1b[${items.length}A`);
      items.forEach((item, i) => {
        const mark = item.on ? "[x]" : "[ ]";
        const note = item.rulesOnly || item.found ? "" : "  (not found here)";
        const line = `${i === at ? ">" : " "} ${mark} ${item.name}${note}`;
        out.write(`\x1b[2K${line.slice(0, width)}\n`);
      });
    };
    readline.emitKeypressEvents(process.stdin);
    process.stdin.setRawMode(true);
    process.stdin.resume();
    draw(true);
    const onKey = (_text, key) => {
      if (!key) return;
      if (key.ctrl && key.name === "c") {
        process.stdin.setRawMode(false);
        out.write("\n");
        process.exit(130);
      }
      if (key.name === "up") at = (at + items.length - 1) % items.length;
      else if (key.name === "down") at = (at + 1) % items.length;
      else if (key.name === "space") items[at].on = !items[at].on;
      else if (key.name === "a") {
        const all = items.every((item) => item.on);
        items.forEach((item) => (item.on = !all));
      } else if (key.name === "return") {
        process.stdin.removeListener("keypress", onKey);
        process.stdin.setRawMode(false);
        process.stdin.pause();
        resolve(items.filter((item) => item.on));
        return;
      }
      draw(false);
    };
    process.stdin.on("keypress", onKey);
  });
}

function ask(question) {
  return new Promise((resolve) => {
    const rl = readline.createInterface({ input: process.stdin, output: process.stdout });
    rl.question(question, (answer) => {
      rl.close();
      resolve(answer.trim());
    });
  });
}

const REPO = "jesselei1102-hue/memflayer";

function sharedFolder(folder) {
  // The home folder or a disk's root holds everything else too; setup refuses both.
  const real = (p) => fs.realpathSync(p);
  if (real(folder) === real(os.homedir())) return "your home folder";
  if (real(folder) === path.parse(real(folder)).root) return "the root of the disk";
  return null;
}

function choose(options) {
  // One choice: arrows move, enter confirms.
  return new Promise((resolve) => {
    let at = 0;
    const out = process.stdout;
    const draw = (first) => {
      const width = Math.max((out.columns || 80) - 1, 20);
      if (!first) out.write(`\x1b[${options.length}A`);
      options.forEach((option, i) => {
        const line = `${i === at ? ">" : " "} ${option.name}`;
        out.write(`\x1b[2K${line.slice(0, width)}\n`);
      });
    };
    readline.emitKeypressEvents(process.stdin);
    process.stdin.setRawMode(true);
    process.stdin.resume();
    draw(true);
    const onKey = (_text, key) => {
      if (!key) return;
      if (key.ctrl && key.name === "c") {
        process.stdin.setRawMode(false);
        out.write("\n");
        process.exit(130);
      }
      if (key.name === "up") at = (at + options.length - 1) % options.length;
      else if (key.name === "down") at = (at + 1) % options.length;
      else if (key.name === "return") {
        process.stdin.removeListener("keypress", onKey);
        process.stdin.setRawMode(false);
        process.stdin.pause();
        resolve(options[at].id);
        return;
      }
      draw(false);
    };
    process.stdin.on("keypress", onKey);
  });
}

function addSkill() {
  // The skills CLI lists every agent it knows and installs the skill for each one picked.
  process.stdout.write(`\nRunning: npx skills add ${REPO} -g\n\n`);
  const done = spawnSync("npx", ["-y", "skills@1", "add", REPO, "-g"], {
    stdio: "inherit",
    shell: process.platform === "win32",
  });
  if (done.status !== 0) return done.status === null ? 1 : done.status;
  process.stdout.write(
    "\nNext: open a session in the folder you want as a workspace, and type /setup-memflayer.\n"
  );
  return 0;
}

async function interactive() {
  const folder = process.cwd();
  const shared = sharedFolder(folder);
  process.stdout.write("memflayer (arrows, enter)\n\n");
  const options = [];
  if (shared) {
    process.stdout.write(
      `This terminal is in ${shared} (${folder}), and a workspace needs a folder of its own.\n` +
        "To set one up from the terminal, cd into it and run npx memflayer again.\n\n"
    );
  } else {
    options.push({ id: "here", name: `Set up this folder: ${folder}` });
  }
  options.push(
    { id: "skill", name: "Add /setup-memflayer to your agents, to set up any folder from a session" },
    { id: "quit", name: "Quit" }
  );
  const choice = await choose(options);
  if (choice === "skill") return addSkill();
  if (choice === "quit") return 0;
  return setUpHere(folder);
}

async function setUpHere(folder) {
  const python = pythonOrExit();
  process.stdout.write(
    "\nWhich agents will you open here? (arrows, space to tick, a for all, enter)\n" +
      "Rules only: Goal, Memory and Skills work through AGENTS.md; sessions are not recorded.\n\n"
  );
  const items = HARNESSES.map((h) => ({ ...h, found: present(h), on: present(h) }));
  const chosen = await pick(items);
  if (chosen.length === 0) {
    process.stdout.write("No agent ticked; nothing was set up.\n");
    return 0;
  }
  let goal = "";
  if (!goalIsSet(folder)) {
    process.stdout.write("\n");
    goal = await ask("What is this workspace for? (Enter to decide later) ");
  }
  for (const harness of chosen) {
    process.stdout.write(`\n== ${harness.name}\n`);
    const args = ["setup", folder, "--harness", harness.id];
    if (goal) args.push("--goal", goal);
    const status = runAdapter(python, args);
    if (status !== 0) return status;
  }
  const names = chosen.filter((h) => !h.rulesOnly).map((h) => h.name);
  if (chosen.some((h) => h.rulesOnly)) names.push("the other agents");
  process.stdout.write(
    `\nDone. Start a new session here in each of: ${names.join(", ")}, so the rules load.\n`
  );
  return 0;
}

function main() {
  const args = process.argv.slice(2);
  restoreTemplateGitignore();
  if (args.length === 0) {
    if (process.stdin.isTTY && process.stdout.isTTY) {
      interactive().then((code) => process.exit(code));
      return;
    }
    process.stdout.write(
      "usage: memflayer                       (at a terminal: set up this folder, or add the setup skill)\n" +
        "       memflayer setup [folder] --harness claude|codex|cursor|antigravity|devin|other [--goal ...]\n" +
        "       memflayer --help                (every command)\n"
    );
    process.exit(2);
  }
  process.exit(runAdapter(pythonOrExit(), args));
}

main();
