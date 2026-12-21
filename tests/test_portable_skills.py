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
