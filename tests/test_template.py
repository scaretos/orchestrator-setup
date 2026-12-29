"""Contract checks on the installable template: what /orchestrator-init relies on."""
import glob
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE = os.path.join(ROOT, "template", ".claude")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def frontmatter(path):
    text = read(path)
    if not text.startswith("---\n"):
        return None
    block = text.split("---\n", 2)[1]
    return {line.split(":", 1)[0]: line.split(":", 1)[1].strip()
            for line in block.splitlines() if ":" in line and not line.startswith(" ")}


class TemplateTests(unittest.TestCase):
    def test_every_placeholder_is_in_the_profile(self):
        profile = read(os.path.join(TEMPLATE, "orchestrator", "profile.md"))
        documented = set(re.findall(r"^\| ([A-Z_]+) \|", profile, re.M))
        used = set()
        for path in glob.glob(os.path.join(TEMPLATE, "**", "*.*"), recursive=True):
            if "orchestrator-init" not in path and path.endswith((".md", ".json", ".py", ".cjs")):
                used |= set(re.findall(r"\{\{([A-Z_]+)\}\}", read(path)))
        self.assertEqual(used - documented, set(), "placeholders missing from profile.md")
        self.assertEqual(documented - used, set(), "profile.md keys no file uses")

    def test_adapt_blocks_are_closed(self):
        for path in glob.glob(os.path.join(TEMPLATE, "**", "*.md"), recursive=True):
            if "orchestrator-init" in path:
                continue
            text = read(path)
            with self.subTest(path=os.path.relpath(path, ROOT)):
                self.assertEqual(text.count("<!-- ADAPT:"), text.count("<!-- /ADAPT -->"))

    def test_skills_and_agents_have_frontmatter(self):
        skills = glob.glob(os.path.join(TEMPLATE, "skills", "*", "SKILL.md"))
        agents = glob.glob(os.path.join(TEMPLATE, "agents", "*.md"))
        self.assertEqual(len(skills), 9)
        self.assertEqual(len(agents), 5)
        for path in skills + agents:
            fm = frontmatter(path)
            with self.subTest(path=os.path.relpath(path, ROOT)):
                self.assertIsNotNone(fm)
                self.assertTrue(fm.get("name"))
                self.assertTrue(fm.get("description"))
                if path in agents:
                    self.assertIn(fm.get("model"), ("opus", "sonnet", "haiku"))

    def test_stage_contracts_and_optional_reviews(self):
        for name in ("stage-implementer", "stage-reviewer"):
            agent = read(os.path.join(TEMPLATE, "agents", name + ".md"))
            self.assertIn("Contracts used", agent)
            self.assertIn("older plans", agent)
        profile = read(os.path.join(TEMPLATE, "orchestrator", "profile.md"))
        for scope in ("plans", "stages"):
            self.assertIn(f"- **Second opinion on {scope}:** off", profile)
        for name in ("codex-review", "debloat", "release-notes"):
            path = os.path.join(TEMPLATE, "skills", name, "SKILL.md")
            self.assertEqual(frontmatter(path)["disable-model-invocation"], "true")

    def test_external_review_question_maps_to_both_switches(self):
        init = read(os.path.join(TEMPLATE, "skills", "orchestrator-init", "SKILL.md"))
        step = init.split("## 4. ", 1)[1].split("## 5. ", 1)[0]
        self.assertIn("AskUserQuestion", step)
        self.assertIn("On first setup, always ask", step)
        self.assertIn("keep saved answers", step)
        for choice, plans, stages in (("Off (default)", "off", "off"),
                                      ("Plans only", "on", "off"),
                                      ("Full stages only", "off", "on"),
                                      ("Plans and full stages", "on", "on")):
            self.assertIn(f"| {choice} | {plans} | {stages} |", step)
        for scope in ("plans", "stages"):
            self.assertIn(f"- **Second opinion on {scope}:**", step)

    def test_settings_upgrade_and_targeted_audit(self):
        import json
        settings = json.loads(read(os.path.join(TEMPLATE, "orchestrator", "settings.snippet.json")))
        guard = settings["hooks"]["PreToolUse"][0]["hooks"][0]
        self.assertIn("guard-write.cjs", guard["command"])
        self.assertEqual(guard["timeout"], 5)
        init = read(os.path.join(TEMPLATE, "skills", "orchestrator-init", "SKILL.md"))
        self.assertIn("`5000`", init)
        audit = read(os.path.join(TEMPLATE, "skills", "restructure-docs", "SKILL.md"))
        self.assertNotIn("~4 KB", audit)
        self.assertIn("No probe may load more", audit)

    def test_skill_names_match_folders(self):
        for path in glob.glob(os.path.join(TEMPLATE, "skills", "*", "SKILL.md")):
            self.assertEqual(frontmatter(path)["name"], os.path.basename(os.path.dirname(path)))

    def test_restructure_docs_is_owner_invoked(self):
        path = os.path.join(TEMPLATE, "skills", "restructure-docs", "SKILL.md")
        self.assertEqual(frontmatter(path).get("disable-model-invocation"), "true")

    def test_restructure_docs_scripts_compile(self):
        import py_compile
        scripts = glob.glob(os.path.join(TEMPLATE, "skills", "restructure-docs", "*.py"))
        self.assertGreaterEqual(len(scripts), 4)
        for path in scripts:
            with self.subTest(path=os.path.relpath(path, ROOT)):
                py_compile.compile(path, doraise=True)

    def test_restructure_docs_scripts_are_referenced(self):
        folder = os.path.join(TEMPLATE, "skills", "restructure-docs")
        skill = read(os.path.join(folder, "SKILL.md"))
        for path in glob.glob(os.path.join(folder, "*.py")):
            self.assertIn(os.path.basename(path), skill)

    def test_restructure_docs_has_two_permission_gates(self):
        skill = read(os.path.join(TEMPLATE, "skills", "restructure-docs", "SKILL.md"))
        self.assertGreaterEqual(skill.count("AskUserQuestion"), 2)
        self.assertIn("disable-model-invocation: true", skill)

    def test_restructure_docs_steps_and_tables(self):
        skill = read(os.path.join(TEMPLATE, "skills", "restructure-docs", "SKILL.md"))
        steps = re.findall(r"^## (\d)\. ", skill, re.M)
        self.assertEqual(steps, [str(i) for i in range(8)], "steps 0-7 in order")
        for column in ("Doc class", "Content class", "Status", "Verdict", "Consumer", "Change", "Original"):
            with self.subTest(column=column):
                self.assertIn(f"| {column} |", skill)

    def test_restructure_docs_uses_its_argument_and_saves_the_audit(self):
        skill = read(os.path.join(TEMPLATE, "skills", "restructure-docs", "SKILL.md"))
        self.assertIn("$ARGUMENTS", skill)
        self.assertIn("{{PLANS_DIR}}/restructure-docs/<date>/audit.md", skill)

    def test_orchestrator_init_steps_and_references(self):
        skill = read(os.path.join(TEMPLATE, "skills", "orchestrator-init", "SKILL.md"))
        steps = [int(n) for n in re.findall(r"^## (\d+)\. ", skill, re.M)]
        self.assertEqual(steps, list(range(1, len(steps) + 1)), "steps numbered in order")
        for ref in re.findall(r"\b[Ss]tep (\d+)\b", skill):
            with self.subTest(ref=ref):
                self.assertIn(int(ref), steps, "a step reference points at no step")

    def test_orchestrator_init_installs_the_language_server_only_with_approval(self):
        skill = read(os.path.join(TEMPLATE, "skills", "orchestrator-init", "SKILL.md"))
        section = re.search(r"^## \d+\. Language server\n(.*?)^## ", skill, re.M | re.S)
        self.assertIsNotNone(section)
        body = section.group(1)
        self.assertIn("AskUserQuestion", body)
        self.assertIn("--scope project", body)
        self.assertIn("/reload-plugins", body)
        self.assertIn("findReferences", body)

    def test_write_plan_steps_and_references(self):
        skill = read(os.path.join(TEMPLATE, "skills", "write-plan", "SKILL.md"))
        steps = [int(n) for n in re.findall(r"^(\d+)\. \*\*", skill, re.M)]
        self.assertEqual(steps, list(range(1, len(steps) + 1)), "steps numbered in order")
        for ref in re.findall(r"\b[Ss]teps? (\d+)(?: and (\d+))?", skill):
            for n in filter(None, ref):
                with self.subTest(ref=n):
                    self.assertIn(int(n), steps, "a step reference points at no step")

    def test_parallel_groups_are_proven_in_the_plan_and_merged_by_the_orchestrator(self):
        skills = os.path.join(TEMPLATE, "skills")
        agents = os.path.join(TEMPLATE, "agents")
        template = read(os.path.join(skills, "write-plan", "template.md"))
        self.assertLess(template.index("## Parallel groups"), template.index("## Stages"))
        for field in ("Files per member", "Code between members", "Runtime", "Merge order"):
            with self.subTest(field=field):
                self.assertIn(f"**{field}:**", template)
        write_plan = read(os.path.join(skills, "write-plan", "SKILL.md"))
        step = re.search(r"^7\. \*\*Group what is independent\.\*\*(.*?)^8\. ", write_plan, re.M | re.S)
        self.assertIsNotNone(step)
        for rule in ("No dependency", "Disjoint files", "No shared code", "Separate runtime",
                     "Nothing decided during the group", "lockfiles", "migrations"):
            with self.subTest(rule=rule):
                self.assertIn(rule, step.group(1))
        self.assertIn("**Parallel groups** (only when step 7 made a group)", write_plan, "self-check item")
        reviewer = read(os.path.join(agents, "plan-reviewer.md"))
        self.assertIn("**Parallel groups:**", reviewer)
        self.assertIn("check that whole group again", reviewer)
        execute = read(os.path.join(skills, "execute-plan", "SKILL.md"))
        section = re.search(r"^## Parallel groups\n(.*?)^## ", execute, re.M | re.S)
        self.assertIsNotNone(section)
        for part in ("git worktree add", "{{WORKTREE_PREP}}", "git cherry-pick", "--abort",
                     "Files per member", "Group check", "git worktree remove"):
            with self.subTest(part=part):
                self.assertIn(part, section.group(1))
        for agent in ("stage-implementer.md", "stage-reviewer.md"):
            with self.subTest(agent=agent):
                self.assertIn("Files per member", read(os.path.join(agents, agent)))

    def test_parallel_stages_switch_turns_every_part_off(self):
        profile = read(os.path.join(TEMPLATE, "orchestrator", "profile.md"))
        self.assertRegex(profile, r"(?m)^## Switches$", "switches section")
        self.assertRegex(profile, r"(?m)^- \*\*Parallel stages:\*\* (on|off)$", "the line the skills grep")
        readers = {
            "write-plan": os.path.join(TEMPLATE, "skills", "write-plan", "SKILL.md"),
            "plan-reviewer": os.path.join(TEMPLATE, "agents", "plan-reviewer.md"),
            "execute-plan": os.path.join(TEMPLATE, "skills", "execute-plan", "SKILL.md"),
        }
        for name, path in readers.items():
            with self.subTest(reader=name):
                text = read(path)
                self.assertIn("Grep `Parallel stages:` in `.claude/orchestrator/profile.md`", text)
                self.assertIn("missing", text, "a missing switch counts as off")
        write_plan = read(readers["write-plan"])
        step = re.search(r"^7\. \*\*Group what is independent\.\*\* (.*?)$", write_plan, re.M).group(1)
        self.assertTrue(step.startswith("First, the switch"), "the switch comes before any grouping rule")
        self.assertIn("skip this whole step", step)
        for name in ("write-plan", "execute-plan"):
            with self.subTest(sequential=name):
                text = read(readers[name])
                self.assertIn("--sequential", frontmatter(readers[name])["argument-hint"])
                self.assertIn("`--sequential` in the arguments is an option", text)
        execute = read(readers["execute-plan"])
        section = re.search(r"^## Parallel groups\n(.*?)^## ", execute, re.M | re.S).group(1)
        self.assertTrue(section.lstrip().startswith("**Sequential**"), "sequential path before the parallel steps")
        init = read(os.path.join(TEMPLATE, "skills", "orchestrator-init", "SKILL.md"))
        self.assertIn("**Parallel stages**", init)
        self.assertIn("- **Parallel stages:** on` or `off`", init)

    def test_restructure_docs_script_calls_use_the_profile_python(self):
        skill = read(os.path.join(TEMPLATE, "skills", "restructure-docs", "SKILL.md"))
        calls = re.findall(r"^\s*(\S+) \.claude/skills/restructure-docs/\w+\.py", skill, re.M)
        self.assertTrue(calls)
        self.assertEqual(set(calls), {"{{PYTHON}}"})


if __name__ == "__main__":
    unittest.main()
