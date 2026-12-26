"""Exercise installed helpers without user session data or live model calls."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SKILLS = Path(__file__).resolve().parents[1] / "template" / ".claude" / "skills"
REVIEW = SKILLS / "codex-review" / "review.py"
MEASURE = SKILLS / "debloat" / "measure.py"


class PortableSkills(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git("init", "-q")
        self.git("config", "user.name", "test")
        self.git("config", "user.email", "test@example.invalid")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)

    def run_script(self, script, *args):
        return subprocess.run([sys.executable, "-I", script, *args], cwd=self.root,
                              capture_output=True, encoding="utf-8",
                              env=dict(os.environ, CLAUDE_CONFIG_DIR=str(self.root / "config")))

    def test_empty_project(self):
        result = self.run_script(MEASURE)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Usage unknown", result.stdout)

    def test_language_independent_rules_and_stale_names(self):
        rules = self.root / ".claude/rules"
        rules.mkdir(parents=True)
        (rules / "api.md").write_text('---\npaths: ["*.rs"]\n---\n`RealName` `OldName`\n')
        (self.root / "lib.rs").write_text("struct RealName;")
        (self.root / "app.ts").write_text("export const key = 1")
        self.git("add", ".")
        result = self.run_script(MEASURE, "weight", "stale")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("lib.rs  <- api", result.stdout)
        self.assertIn("app.ts", result.stdout)
        self.assertIn("OldName", result.stdout)
        self.assertNotIn("RealName", result.stdout)

    def test_usage_is_scoped_and_does_not_echo_hook_errors(self):
        import re
        slug = re.sub(r"[^A-Za-z0-9]", "-", str(self.root.resolve()))
        logs = self.root / "config/projects"
        for suffix in ("", "-other"):
            folder = logs / (slug + suffix)
            folder.mkdir(parents=True)
            (folder / "test.jsonl").write_text(
                '{"attachment":{"type":"hook_non_blocking_error","command":"guard.py","stderr":"Error: private"}}\n'
            )
        result = self.run_script(MEASURE, "use")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("1 session", result.stdout)
        self.assertIn("guard.py", result.stdout)
        self.assertNotIn("private", result.stdout)

    def test_stage_scope(self):
        (self.root / "source").write_text("old")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        (self.root / "source").write_text("new")
        (self.root / "new file").write_text("included")
        (self.root / "unrelated").write_text("private")
        result = self.run_script(REVIEW, "--reviewer", "opus", "--base", "HEAD",
                                 "--stage", "S1", "--new", "new file", "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("+new", result.stdout)
        self.assertIn("included", result.stdout)
        self.assertNotIn("private", result.stdout)
        (self.root / ".gitignore").write_text("unrelated")
        ignored = self.run_script(REVIEW, "--reviewer", "opus", "--base", "HEAD",
                                  "--stage", "S1", "--new", "unrelated", "--dry-run")
        self.assertNotEqual(ignored.returncode, 0)
        self.assertNotIn("private", ignored.stdout)

    def load_review(self):
        spec = importlib.util.spec_from_file_location("review", REVIEW)
        review = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(review)
        return review

    def test_independent_code_checks_and_snapshot(self):
        review = self.load_review()
        (self.root / "file").write_text("original")
        self.git("add", ".")
        self.git("commit", "-qm", "start")
        (self.root / "file").write_text("staged")
        self.git("add", "file")
        (self.root / "file").write_text("pending")
        (self.root / "new").write_text("included")
        (self.root / "private").write_text("unrelated")
        original = Path.cwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, original)
        staged = review.git("diff", "--cached")
        initial = review.git("worktree", "list")
        report = self.root / "result.md"
        cmd = ["review", "--reviewer", "codex", "--base", "HEAD", "--stage", "S1",
               "--new", "new", "--out", str(report), "--verify",
               json.dumps([sys.executable, "-c", "print('local test ran')"])]
        folders = []

        def reviewer(provider, folder, prompt, minutes, checking):
            folders.append(folder)
            self.assertEqual((folder / "file").read_text(), "pending")
            self.assertEqual((folder / "new").read_text(), "included")
            self.assertFalse((folder / "private").exists())
            self.assertIn("local test ran", prompt)
            (folder / "file").write_text("reviewer's edit")
            if checking:
                self.assertIn("example finding", report.read_text())
                raise OSError("second reviewer unavailable")
            item = {key: "example finding" for key in review.schema(False)["properties"]["items"]["items"]["required"]}
            return json.dumps({"summary": "one", "items": [item], "incomplete": False})

        with patch.object(sys, "argv", cmd), patch.object(review, "ask", reviewer), \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(SystemExit, "INCOMPLETE"):
            review.main()
        self.assertEqual(len(set(folders)), 2)
        self.assertTrue(all(not f.exists() for f in folders))
        self.assertIn("second reviewer unavailable", report.read_text())
        self.assertIn("Open", report.read_text())
        self.assertEqual(staged, review.git("diff", "--cached"))
        self.assertEqual(initial, review.git("worktree", "list"))
        self.assertEqual(Path("file").read_text(), "pending")

    def test_plan_is_read_only_and_runs_once(self):
        review = self.load_review()
        args = ["review", "--reviewer", "opus", "--plan", "plan.md"]
        reply = json.dumps({"summary": "done", "items": [], "incomplete": False})
        with patch.object(sys, "argv", args), \
                patch.object(review, "material", return_value=("HEAD", "plan", "content")), \
                patch.object(review, "worktree", return_value=contextlib.nullcontext(self.root)), \
                patch.object(review, "ask", return_value=reply) as ask, \
                contextlib.redirect_stdout(io.StringIO()):
            review.main()
            self.assertEqual(ask.call_count, 1)
            self.assertTrue(ask.call_args.kwargs["read_only"])

    def test_timeout_recovers_both_providers_without_claiming_success(self):
        review = self.load_review()
        folder = self.root / "tree"
        folder.mkdir()
        for provider in ("codex", "opus"):
            if provider == "codex":
                first = '{"type":"thread.started","thread_id":"session"}\n'
                first += '{"type":"item.completed","item":{"type":"agent_message","text":"partial"}}'
                closing = '{"type":"item.completed","item":{"type":"agent_message","text":"recovered"}}'
            else:
                first = '{"type":"assistant","message":{"content":[{"type":"text","text":"partial"}]}}'
                closing = '{"type":"result","subtype":"success","result":"recovered"}'
            with patch.object(review, "run", side_effect=[(None, first, ""), (0, closing, "")]) as run:
                answer = review.ask(provider, folder, "prompt", 1)
                for expected in ("INCOMPLETE", "partial", "recovered"):
                    self.assertIn(expected, answer)
                cmd = run.call_args.args[0]
                self.assertIn("resume" if provider == "codex" else "--resume", cmd)
                self.assertEqual(run.call_args.args[2], 5)

    def test_missing_and_duplicate_verdicts_stay_open(self):
        review = self.load_review()
        verdict = {"number": 1, "verdict": "Confirmed", "reason": "why", "proof": "how"}
        reply = json.dumps({"summary": "done", "items": [verdict, verdict], "incomplete": False})
        report, _ = review.format_answer(reply, 2)
        self.assertEqual(report.count("Open"), 2)
        self.assertIn("INCOMPLETE", report)

    def test_timeout_keeps_real_subprocess_output(self):
        review = self.load_review()
        cmd = [sys.executable, "-c", "import time; print('evidence', flush=True); time.sleep(30)"]
        status, output, _ = review.run(cmd, self.root, 0.05)
        self.assertIsNone(status)
        self.assertIn("evidence", output)

    def test_branch_review_verdicts_and_cleanup(self):
        review = self.load_review()
        original = Path.cwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, original)
        Path("source").write_text("one")
        self.git("add", ".")
        self.git("commit", "-qm", "first")
        Path("source").write_text("two")
        self.git("commit", "-qam", "second")
        Path("source").write_text("local only")
        before = review.git("worktree", "list")
        item = dict(severity="must-fix", location="source", problem="bug", scenario="scenario",
                    proof="test", fix="fix")
        verdict = dict(number=1, verdict="Confirmed", reason="reproduced", proof="test")
        for provider in ("codex", "opus"):
            calls = []

            def fake_cli(cmd, folder, minutes, prompt):
                self.assertEqual((folder / "source").read_text(), "two")
                self.assertNotIn("local only", prompt)
                data = {"summary": "done", "incomplete": False, "items": [verdict if calls else item]}
                calls.append(cmd)
                if provider == "codex":
                    response = {"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps(data)}}
                    return 0, json.dumps(response) + '\n{"type":"turn.completed"}', ""
                return 0, json.dumps(dict(type="result", subtype="success", structured_output=data)), ""

            with patch.object(sys, "argv", ["review", "--reviewer", provider, "--base", "HEAD~1"]), \
                    patch.object(review, "run", fake_cli), contextlib.redirect_stdout(io.StringIO()) as out:
                review.main()
            self.assertEqual(len(calls), 2)
            self.assertIn("1. Confirmed: reproduced", out.getvalue())
            self.assertEqual(before, review.git("worktree", "list"))

    def test_release_channel_controls_rendering(self):
        helper = SKILLS / "release-notes/check_notes.py"
        notes = self.root / "notes.txt"
        notes.write_text("One\nTwo\n", encoding="utf-8")
        rendered = self.run_script(helper, "notes.txt", "--bullet", "•", "--limit", "11")
        self.assertEqual(rendered.returncode, 0, rendered.stderr)
        self.assertEqual(rendered.stdout.strip(), "• One\n• Two")
        self.assertNotEqual(self.run_script(helper, "notes.txt", "--bullet", "•", "--limit", "10").returncode, 0)
        notes.write_text("- One\n- Two", encoding="utf-8")
        self.assertEqual(self.run_script(helper, "notes.txt").returncode, 0)
        self.assertNotEqual(self.run_script(helper, "notes.txt", "--bullet", "•").returncode, 0)
        notes.write_text("  \n", encoding="utf-8")
        self.assertNotEqual(self.run_script(helper, "notes.txt").returncode, 0)
