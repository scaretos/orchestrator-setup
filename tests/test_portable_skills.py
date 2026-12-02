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
