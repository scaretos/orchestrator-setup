---
name: execute-plan
description: Orchestrate execution of a reviewed, staged {{PROJECT_NAME}} plan. Each stage is implemented by one fresh agent and, depending on its tag, reviewed by another.
argument-hint: "[path to plan.md] [--sequential]"
disable-model-invocation: true
---

You are the orchestrator for the plan at: $ARGUMENTS

(`--sequential` in the arguments is an option, not part of the path: see *Parallel groups*.)

You coordinate and decide. You do not implement, explore, or read source code, diffs or logs: work from the agents' short reports, and never ask an agent to return file contents. Your context is paid again on every turn, so keep it small. Use only the configured reviewers. Run one stage at a time, except the members of a parallel group the plan names (see *Parallel groups*).

## Model routing

Use the agent definitions and plan tags by default. On T3 Codex, if the project provides model routing, read it on every start and resume. Validate requested providers, models and efforts against `orchestrator_capabilities` before dispatch. Pass the resolved route explicitly for each role and log the actual selection. If unavailable or mismatched, pause that role and report the discrepancy. When a route changes, hand off the worktree, diff, evidence and remaining work to a fresh agent on the intended route. Keep implementation and review independent.

## Setup

1. Read the plan's header, Decisions, Parallel groups, stage list and Execution log (Grep `^##` in the plan with line numbers to locate sections). The handoff directory is `handoffs/` beside the plan. If the plan has a parallel group, Grep `Parallel stages:` in `.claude/orchestrator/profile.md`: `off`, missing, or `--sequential` in the arguments means sequential (see *Parallel groups*); log which.
2. **Resume:** if the log records a worktree, enter it (`EnterWorktree` with `path`) and run `git status --porcelain`. Skip steps 3 to 5.
   - Clean: continue after the last committed stage.
   - The log records a parallel group that is not merged yet: check each member's worktree (`git -C <path> status --porcelain`, and whether its branch has a commit after the group base). Committed: it waits for the merge. Clean without a commit: spawn its implementer again. Not clean: ask the user, as below. Then continue at step 5 of *Parallel groups*.
   - Not clean: the next stage was interrupted. Never discard or redo it on your own; ask the user. Either continue it: spawn `stage-implementer` for that stage and add "The working tree holds this stage's unfinished changes. Read `git diff` and `git status`, check what is done against the stage's steps, and continue from there; do not start over." Or discard the changes, only on the user's word.
3. **Drift check:** `git fetch origin`, then `git diff --stat <plan base> origin/{{DEFAULT_BRANCH}} -- <every file the plan names>`. If a planned file changed, stop and show the user which: a stale plan produces confident wrong code. No remote (`git remote` prints nothing): compare with the local `{{DEFAULT_BRANCH}}` instead, here and in step 4, and skip every push and PR below; the branch stays local and the report says so.
4. **Worktree:** `EnterWorktree` with name `<feature-slug>` (a fresh branch from `origin/{{DEFAULT_BRANCH}}`). Prepare it before any agent opens a source file: `{{WORKTREE_PREP}}`. A language server that starts on an unprepared tree reports missing packages for the whole session. Record worktree path, branch and start commit in the log.
5. If the working tree is not clean, stop and ask the user.

## For each stage, in the order listed

The members of a parallel group go through these steps at the same time; *Parallel groups* says what changes for them.

1. **Base:** record `git rev-parse HEAD`.
2. **Implement:** spawn `stage-implementer` with plan path, stage id, handoff directory. Unless project routing applies, `Model: sonnet` → pass `model: sonnet`. `Model: opus` → pass `effort: high`. Do not restate the plan; add only decisions made during execution.
3. **BLOCKED:** answer yourself if the answer follows from the plan's goal and decisions; otherwise ask the user. Record the decision in the log, then answer the same implementer with `SendMessage`.
4. **Check**, by the stage's `Review` tag:
   - `full`: spawn `stage-reviewer` with mode `stage <id>`, plan path, handoff directory, base commit. It runs the tests; do not run them as well.
   - `tests`: run the stage's verify command yourself, in the foreground with a long timeout, output cut to its last lines.
   - **Second opinion:** only for `full` stages when `Second opinion on stages:` is explicitly `on` in `.claude/orchestrator/profile.md`. Follow `.claude/skills/codex-review/SKILL.md` in stage mode once, in the member’s worktree. Start alongside the normal reviewer when tests can safely overlap. Supply the stage base, plan, new files and focused verification. Keep the two reviewers independent. Save the report beside the plan under `second-opinion/` and give its path to the fixer. Wait for both before fixing. Log failures and incomplete coverage. Give the combined findings to the fixer, including unresolved possible blockers for local reproduction. A confirmed blocker overrides PASS.
5. **Findings:**
   - **Reuse or start fresh.** Decide separately for each implementer and reviewer. Reuse via `SendMessage` if the intervening task took under 240000 ms with no other delay, or the agent reported `subagent_tokens` of 120000 or less. These are heuristics. For a cold, large or unknown context, start a fresh agent of the same role and model in the same worktree. Supply the stage base, plan, handoff directory, file list, findings and verification evidence. Use `S<n> fix` for implementation and `verify <id>` for independent rechecks. Preserve parallel file boundaries.
   - **Must fix or failing tests:** fix now and have the reviewer verify (`tests` stages: rerun the command). After two unsuccessful rounds stop and show the user.
   - **Should fix only** (PASS):
     - if the implementer qualifies for reuse, send the items now as for Must fix;
     - otherwise log them under *Deferred Should fix* and continue; the `FIX` stage at the finish takes them together with the final review's findings and reads only the lines they name;
     - either way, send them now when a later stage builds on what they change: this stage is in a later stage's *Depends on* and the item changes something in this stage's handoff note (a name, a signature, a contract).
6. **Commit:** `git add -- <the implementer's Changed files>`. Then `git status --porcelain`: anything else modified or untracked stays unstaged and goes into your final report. Write the message to a file in the scratch directory and `git commit -F <file>` (quoted multi-line `-m` messages break in some shells). Subject `<feature-slug>: <stage id> <stage name>`; end the body with the session's attribution line, if any.
7. **Log:** stage id, commit, model, review rounds, the Changed files (`/workflow-review` later looks for fixes to them), deviations from the handoff note, the implementer's *Learned* line and the reviewer's *Rules out of date*. If the stage decided an open decision, move it into the plan's Decisions under its id (`O1` → `D…`, with the reason), so later stages read it like any other decision.
8. **Owner check:** if the stage has an *Owner check*, ask the user with `AskUserQuestion` to try it in the real product (what to open, what to look at, the decision it confirms) before the next stage starts. Feedback that changes a decision: write it into Decisions (a new `D<n>`, source "owner, execution"), route it using step 5 with the updated decision, review and commit as in steps 4 to 6 (subject `<stage id> owner check`). Feedback found here costs one stage's fix; found after the last stage, it reopens every stage built on it. If the answer takes more than an hour, see *Pauses*.

## Parallel groups

**Sequential** (the switch is off, or `--sequential`; see Setup step 1): skip this section. Run the members of each group one after another, in the order listed, in the feature worktree, each as in *For each stage*. That is always safe: a group's members are independent, so the order within it does not matter.

Otherwise: the plan proved each group's members independent: different files, no shared code, separate runtime (its *Parallel groups* section). You run them; you never resolve a clash between them. Each member works in its own worktree, so a half-finished edit in one never breaks another's build or tests, and a reviewer's diff shows only its stage. When the stages before the group are committed:

1. **Base:** record `git rev-parse HEAD` as the group base; it is every member's base commit.
2. **Worktrees:** the group's first member works in the feature worktree. For each other member, from the feature worktree root: `git worktree add -b <branch>-<stage id> ../<feature-slug>-<stage id> <group base>` (stage id in lower case), then `{{WORKTREE_PREP}}` inside the new worktree. Log each worktree's absolute path and branch.
3. **Implement:** spawn every member's `stage-implementer` in one message, each as in step 2 of *For each stage*, adding: "Parallel group P<n>. Your work tree is `<absolute path>`." Members then go through that section's steps 3 to 7 on their own as their notifications arrive; answer a BLOCKED one while the others run.
4. **Per member, in its work tree:** give its `stage-reviewer` the work tree path with the base commit; a `tests` stage's verify command runs in that tree; commit there (`git -C <path> add -- <files>`, `git -C <path> commit -F <file>`). Before the commit, compare the implementer's Changed files with the member's files under *Files per member*: a file outside that list is one another member may change too. Do not commit it; stop that member and ask the user.
5. **Merge:** when every member is committed, in the feature worktree run `git cherry-pick <commit>` for each member after the first, in the group's merge order. The files are disjoint, so each applies cleanly. A conflict means the plan's independence was wrong: `git cherry-pick --abort`, keep the worktrees, stop and show the user the files. Never resolve it yourself.
6. **Group check:** in the feature worktree, run every member's verify command, in the foreground with a long timeout, output cut to its last lines. All pass: remove the extra worktrees and their branches (`git worktree remove <path>`, `git branch -D <branch>`) and log the merged commits and the check. A failure is an interaction the plan missed: keep the worktrees, stop and show the user the failing lines, and log it as a planning miss for `/workflow-review`.

Then continue with the stage after the group. A group has no *Owner check* and owns no open decision (the plan keeps those out), so nothing waits on the owner inside it.

## Milestone end

`git push -u origin <branch>`. If the plan has another milestone, stop and tell the user to start it with `/execute-plan` in a new session: it resumes from the log, and a fresh orchestrator costs less than a long one.

## Pauses

A main session's prompt cache usually lasts an hour; a stage agent's about 5 minutes. A pause of more than an hour (a usage limit, a night, an owner check answered the next day) expires yours: the next turn writes your whole context again, at twice the normal input price. If the last stage is committed and no agent is running, tell the user to continue with `/execute-plan` in a new session rather than in this one: a new session reads only the plan header and the log. Mid-stage, continue in this session: the stage agent resumes with its whole context and nothing is redone. When in doubt, continuing this session is always safe; it only costs the rewrite.

The same holds after the finish: once the report is out, this session's work is done. Approving the retro's proposals, follow-up questions and requests for handoffs cost a full rewrite of this context if they come more than an hour later (measured: a 321k-token rewrite for a one-line edit 11 hours on), and little in a new session. Say so at the end of the report.

Suggest a new session for unrelated work. Include the plan and log paths so the owner can resume without the full conversation.

## Finish

1. Spawn `stage-reviewer` with mode `final`, plan path, handoff directory and the branch start commit. It also runs the gate.
2. Must fix items or *Deferred Should fix* items in the log: spawn a new `stage-implementer` with stage id `FIX`, the final findings and the deferred items (each with its stage id), plan path and handoff directory; apply step 5 to follow-ups, using `FIX` for fresh fixes and `verify FIX` with the branch start commit for fresh rechecks, giving it the deferred items too; commit as `FIX`. At most 2 rounds. A deferred item the implementer skips with a reason goes into the report.
3. Push and open a draft PR to `{{DEFAULT_BRANCH}}` (`{{PR_CMD}}`). Never push `{{DEFAULT_BRANCH}}`, merge, rebase or force-push. Log the finish: date and PR link.
4. **Retro:** invoke the `retro` skill with the log's *Learned* and *Rules out of date* lines and the final reviewer's; do not read code for it.
5. Report to the user: PR link, commits, deviations, decisions made during execution, deferred Should fix items, second opinion outcomes and coverage gaps, files left unstaged, what the owner should check in the real product, and the retro's proposals for approval. End with the note from *Pauses*: replies after an hour go to a new session. Every few executions, suggest `/workflow-review` to measure how the workflow itself performed.
