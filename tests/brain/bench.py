"""A throwaway workspace with a real sprint, whose harness CLIs are small Python commands."""

from __future__ import annotations

import json
import subprocess
import sys


def git(folder, *args):
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   check=True, capture_output=True)


class Bench:
    """A throwaway workspace with a real sprint; the harness CLIs are small shell commands."""

    def __init__(self, root):
        from brain.sprint import start_sprint

        self.workspace = root / "ws"
        self.workspace.mkdir()
        git(self.workspace, "init", "-q", "-b", "main")
        for key, value in (("user.name", "t"), ("user.email", "t@t")):
            git(self.workspace, "config", key, value)
        (self.workspace / ".gitignore").write_text("work/\nmemory/\ninstalled\n")
        (self.workspace / "code.txt").write_text("start\n")
        git(self.workspace, "add", ".")
        git(self.workspace, "commit", "-qm", "start")
        for home, name in ((".claude", "settings.json"), (".codex", "hooks.json"),
                           (".cursor", "hooks.json"), (".agents", "hooks.json")):
            (self.workspace / home).mkdir()
            (self.workspace / home / name).write_text('{"x": {"command": "write-trace.py"}}')
        self.sprint = start_sprint(self.workspace, "tiny", None)
        self.replies = {}
        self.write_tasks()

    def write_tasks(self, ids=("1", "2"), auditor="cursor", **top):
        import yaml

        tasks = [{"id": i, "goal": "g", "acceptance": ["a"], "coder": "codex",
                  "auditor": auditor} for i in ids]
        data = {"topic": "tiny", "target": str(self.workspace), "test": "true", **top,
                "tasks": tasks}
        (self.sprint.folder / "tasks.yaml").write_text(yaml.safe_dump(data))

    def command(self, harness, role, prompt, **_):
        """The stand-in for a harness CLI: prints the reply set for it, after `sleep` seconds."""
        reply = self.replies.get((harness, role), {})
        code = ("import sys,time;time.sleep(float(sys.argv[1]));sys.stdout.write(sys.argv[2]);"
                "sys.stderr.write(sys.argv[3]);sys.exit(int(sys.argv[4]))")
        return [sys.executable, "-c", code, str(reply.get("sleep", 0)), reply.get("out", "done"),
                reply.get("err", ""), str(reply.get("exit", 0)), prompt]

    def start(self, task, role, **kw):
        from brain.start import start

        return start(self.sprint, task, role, command=self.command, installed=lambda _h: True, **kw)

    def wait(self):
        from brain.status import wait

        return "\n".join(wait(self.sprint, timeout_s=30, poll_s=0.05))

    def coded(self, task="1", **kw):
        """Task coded and through its gate, ready for an auditor."""
        self.start(task, "coder", **kw)
        assert "gate" in self.wait()

    def run_file(self, run):
        return json.loads((self.sprint.folder / "runs" / f"{run}.json").read_text())


def cursor_says(*texts):
    """Cursor's stream for a run that said `texts`, one message each."""
    events = [{"type": "assistant", "message": {"content": [{"type": "text", "text": t}]}}
              for t in texts]
    return "\n".join(json.dumps(e) for e in [*events, {"type": "result", "result": "".join(texts)}])
