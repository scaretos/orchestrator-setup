---
name: debloat
description: Slim down this project's Claude Code setup (CLAUDE.md files, rules, references, skills, agents, memory, hooks and settings). Finds what is outdated, obsolete, repeated, wordy or too rarely needed to load by itself, and proposes to remove, merge, tighten or move it. Adds nothing. Owner-invoked, every few weeks.
argument-hint: "[files or areas to look at; default: what costs the most]"
disable-model-invocation: true
---

Make the setup lighter: what stays is what sessions regularly need. Focus: `$ARGUMENTS` (empty: step 2 picks).

This skill only takes away, tightens or moves. New knowledge comes through `/retro`, the workflow's logic through `/workflow-review`, a full audit against the code through `/restructure-docs`. What you find for one of them goes into the report, not into the diff.

## Rules

- **Meaning before size.** There is no size target, and "too long" is never a reason. Every change names what is wrong with the text: false, no longer needed, rarely needed, said elsewhere, or loaded where it is not needed.
- **Rarely needed is a reason to delete**: it costs context every time it loads and helps almost no session. True is not enough to stay. Git keeps the old text.
- **Moving is for text that is needed regularly, but only when one part is changed.** It moves word for word to `.claude/reference/`, which loads nothing until it is opened. It is not a place to park what should be deleted, and rarely needed text already there goes too.
- **A recorded fact is kept whole or deleted whole,** never shortened until it says something else: an owner decision, a measurement, a past bug, with its condition, number and reason.
- **No project or memory file is changed before the owner agrees,** and "nothing worth changing" is a good result.

## 1. Measure

Measure the current checkout. Before applying approved edits, use the project’s normal branch workflow. Read `kept.md` beside this file if it exists: what the owner decided to keep. Do not propose it again without new evidence.

```bash
{{PYTHON}} .claude/skills/debloat/measure.py            # all sections, a few seconds
{{PYTHON}} .claude/skills/debloat/measure.py use --days 60
{{PYTHON}} .claude/skills/restructure-docs/check_rules.py --repo .   # dead paths: globs
```

Its docstring says what each section means. For what the harness itself loads (plugins, MCP tools, synced skills), ask the owner to run `/context` if its output is not in the conversation. Do not read `~/.claude.json`, `.mcp.json`, `settings.local.json` or user settings: they can hold secrets. The tracked `.claude/settings.json` is fine.

## 2. Pick

One run covers what can be judged well in one session, usually three to five files, plus the `stale` list and everything that loads in every session. Take the files with the most *KB loaded in all*, then those that load for many source files that do not need them. Say what you picked, why, and what waits for the next run.

## 3. Judge

Read each picked file whole and go through it paragraph by paragraph. For each one ask: which task goes wrong without this, how often does that task come up, and does it meet the text here?

| Finding | How you know | Proposal |
|---|---|---|
| **Outdated** | The code, a test or a newer decision says otherwise. Look it up; a name in the `stale` list can belong to a dependency or another repository, or be named there because it is *not* used | Correct it, or remove it if nothing true is left |
| **Obsolete** | What it guards against is gone: a removed tool, a finished migration, a merged branch, a workaround for a fixed bug or for an older model's limit | Remove it; ask first when it is an owner's rule |
| **Repeated** | The same statement in two files that load together, or one that the code or the documentation states just as plainly | Keep it where it is needed first, point there from the other. An agent that never sees the first file keeps its copy |
| **Wordy** | History (dates, PR numbers, how it was found), the same point twice, a list of what the code shows at a glance | Tighten to what still says all of it: condition, reason, exception. If you cannot, leave it |
| **Rarely needed** | True, but you cannot name a task that comes up regularly and needs it: one special case, one file's oddity, how a finished piece of work was measured or built. A rule that loads often can be full of this; the load count of the file says nothing about the paragraph | Delete it. If a mistake there would be costly (data loss, a compatibility or security regression), or it is an owner decision, flag it for an explicit owner decision instead |
| **Needed for one part only** | Whoever changes that part needs it regularly; everyone else who loads the file does not | Move it word for word to the file's `.claude/reference/` file, and lead there from the rule's table |
| **Loaded too widely** | `weight` shows the rule on files it does not help with | Narrow its `paths:` |
| **Unused** | A skill, agent, hook, permission or MCP server with no or hardly any use in `use` | Propose removal, and say what it costs today (a skill only the owner starts loads nothing until then). A hook that stopped mistakes earns its place |

Memory notes count too, with the same table. For them: finished work whose outcome is in the repository can go; an owner's preference that still guides the work stays; index lines are one short line each. `CLAUDE.md` sections that skills and agents name (*The gate*, *Reading rules*, …) keep their names.

Missing usage data is unknown. Confirm infrequent use with the owner before proposing removal. Preserve sourced measurements and costly safeguards unless contradicted or explicitly retired.

A review, a test or a check in the workflow's skills and agents is not bloat. Their wording may be tightened, what they check may not change.

## 4. Propose

Write `{{PLANS_DIR}}/debloat/<date>.md`: one row per change with file and line, finding, evidence, proposal, and what gets lighter. For every wordy or outdated text show the old and the new wording in full, and for every deletion the full text that goes.

In the chat: the totals per finding, the changes that matter most, every marked row, everything you are unsure about, and the path to the file. Then ask with `AskUserQuestion`, one question per group (deletions, marked deletions, moves, rewording, harness and settings), so that one doubtful group does not hold up the rest.

## 5. Apply and check

Apply only what was approved. Changes to `.claude/settings.json`, hooks and MCP need their own yes, naming the entry.

- **Moves first,** in a commit of their own, and check them: `{{PYTHON}} .claude/skills/restructure-docs/verify_move.py loss --strict --base <commit> --old <file> --new <rule> <reference>` exits 0. It does not compare the header with `paths:`; look at that in the diff.
- **Then removals and rewording:** the same script with `facts` lists the words that disappeared. Account for each name, number and path in it.
- **Pointers:** Grep the old file names, headings and labels, in code comments too.
- **Memory is not in git:** copy a note to the job's temporary folder before you change it.
- `check_rules.py` reports no dead glob, and `measure.py weight` shows what got lighter.

Follow CLAUDE.md for verification. Exercise any changed hook against a temporary fixture.

What the owner wanted kept goes into `kept.md`: date, file, the text's first words, the reason. Commit with a last line `Debloat: <files>`, which is how the next run finds this one, and follow the project’s PR policy.

End with: before and after of what loads, what was removed for good, what moved, what waits for next time, and what to watch: whether fix rounds or review findings go up on the next feature. If they do, bring back the text that was missed (`git show <commit>~1:<file>`).
