# How it works, and why

The workflow's goal is good work on large codebases: every decision made before the code, each stage on the model it needs, every stage reviewed before it's committed. Keeping each context small serves that goal, and it also makes every turn cheaper. This page starts with how a session's context and cost behave, because many rules follow from it, then explains each part of the workflow and the reason behind its rules. The skills and agents state the rules briefly; this is the long form for when you want to change one.

## How context and cost behave

Every turn of a Claude Code session sends the whole conversation again: system prompt, tool definitions, `CLAUDE.md`, every file read, every tool result. Prompt caching makes the repeated part cheaper, but not free:

- **Cache read:** about 0.1× the input price, paid on **every turn** for the whole context.
- **Cache write:** 1.25× (5-minute cache) or 2× (1-hour cache), paid for every new token and for the **whole context again** once the cache has expired.
- **Output:** about 5× the input price.

So the cost of a session is roughly *turns × context size × 0.1*, plus a full rewrite after every idle gap longer than the cache lifetime. In the measured builds, cache reads were 42–68% of all cost. Two levers dominate:

1. **Context size per turn.** Whatever an agent reads stays in its context and is paid again on every later turn. Reading a 2,000-line file to find one method costs those 2,000 lines on every turn that follows.
2. **Number of turns.** Every extra turn re-reads everything. Independent calls sent in one message cost one turn, not three.

Model choice multiplies both: Sonnet costs about 0.6× of Opus per token, Haiku about 0.2×.

## Why not one long session?

A long session's context only grows. By the end of a large feature it carries every file read, every test output and every dead end, and pays for all of it on every turn. Contexts of 300k–765k were measured. Splitting the work keeps each context small, but each agent starts cold and has to learn the code again. The workflow resolves that trade-off by having one session (the planner) learn the code once and write down exactly what each stage needs.

That is also why small work gets no agents. With at most 3 stages, the cold starts cost more than the long context they avoid.

## The planner: `/write-plan`

The planner runs in your main session, because it needs you: every decision with more than one reasonable answer and real consequences is asked, with options and a recommendation. It writes:

- **Decisions** (`### D1 …`), each with what, why and its source (you, a memory, the code, a measurement). Implementers never revisit them. *Why:* a choice made by an implementer is invisible until a reviewer or you notice it, and then it costs a fix round or a rebuild.
- **Open decisions** (`### O1 …`): what can only be known after measuring or building something, with the stage that decides it, the criteria and what each answer leads to. *Why:* a guess written as a decision gives an implementer confidence it shouldn't have.
- **Measured facts:** behaviour of external systems, measured now with a probe. *Why:* "the API returns X" is the most common wrong assumption, and every stage built on it inherits the error.
- **Contracts** (`### C1 …`): exact signatures and shapes between stages, including error and empty cases.
- **Stages,** each one concern, with the decisions and contract IDs it uses, the line ranges to read first, the tests to write before the code (inputs, expected result, source), edge cases, acceptance criteria and a verify command. Concerns that touch the same files share a stage. *Why:* a file read by two stages is paid for twice, and a file count says little about the work: a one-line change in twelve files is a small stage, two files the agent must understand in full can be a large one.

### Parallel groups

Stages that provably don't touch each other's work can run at the same time. The planner decides this, not the orchestrator, because the execution has no good way to resolve a clash: two agents that edited the same file, or one whose stage quietly relied on code the other changed, would need someone to understand both stages, and nobody in the execution has. So a group (`P1: S2, S3`) is written into the plan with its evidence, and each line of that evidence is checked by the self-check and again by the plan reviewer:

- **No dependency** between members, directly or through a stage between them.
- **Disjoint files**, counting more than *Files owned*: test files, fixtures, the docs and changelog of *Same piece of work*, and the files tools change as a side effect, such as a lockfile when a dependency is added, generated code, snapshots, migration numbers, registrations, and index or project files. These side-effect files are where "independent" stages usually collide.
- **No shared code:** no member calls, extends, tests or reads code another member changes. The planner has already looked up those callers for the quality bar.
- **Separate runtime:** the verify commands can run at the same time. A worktree separates files, not ports, databases or external accounts.
- **Nothing decided inside the group:** no open decision and no owner check, since either can change a decision another member is building on.
- **Worth it:** each member is a full implement-and-review cycle, at most three per group.

Parallelism saves wall-clock time, not tokens: every member costs what it would cost sequentially, plus a worktree prep for each member after the first and one group check. A review fix that adds a file to a member can break its group, so after a revision both the planner and the reviewer check the whole group again.

**Turning it off.** Parallel stages carry risks the sequential path doesn't have: worktree preps, a faster drain on the usage limit, and a stop at the merge when the proof was wrong. So they have a switch, `- **Parallel stages:** on | off` under *Switches* in `.claude/orchestrator/profile.md`. `/orchestrator-init` asks you about it, and the skills read it each time they run, so editing that one word applies to the next plan or execution. With `off`, `/write-plan` skips its grouping step entirely, the plan reviewer treats any group as a Must fix, and `/execute-plan` runs the members of a group already written one after another. That is always safe, since a group's members are independent. For a single run, `/write-plan --sequential …` or `/execute-plan <plan> --sequential` does the same. A profile from before 1.5.0 has no switch, and a missing switch counts as off.

### Why the plan's layout matters

Agents read the plan by heading: they grep `^##`, then read only the lines of their own sections. So every decision has its own heading, a fact only one stage needs sits in that stage, and nothing is "see elsewhere". Measured before this layout: a third of the plan text agents read was outside their needs.

### The self-check

Before the plan reviewer sees the plan, the planner runs a checklist. Every item on it is a Must fix that a review round once had to find: test filters that miss a class, checks that pass on the plan's base but fail after earlier stages land, expected values that don't recompute from their inputs, commands that don't run in the target shell. A review round costs a fresh Opus context reading the plan and the code; a self-check costs a few greps. This is the general pattern of the improvement loop: **a defect found late becomes a check earlier.**

### The plan reviewer

An Opus agent with no stake in the plan, told to assume it holds at least one wrong assumption. It verifies claims against the code, looks up the callers of every member the plan changes for ones no stage covers, checks the design and the tags, and reports READY or REVISE with concrete replacement text. A follow-up round checks only the sections the planner changed, because every measured round-2 finding sat in changed sections.

## The orchestrator: `/execute-plan`

It runs in a **new** session and is deliberately blind. It reads the plan's header, decisions, stage list and log, and from then on only agents' reports (at most 15–30 lines each). It never reads code, diffs or logs. *Why:* the orchestrator lives for the whole build, so anything it reads is paid for on every one of its turns until the end. One early orchestrator re-ran every stage's tests itself, peaked at a 765k context and cost about a quarter of the build.

Per stage it:

1. records the base commit;
2. spawns a `stage-implementer` (Sonnet if the plan tags the stage `Model: sonnet`, else Opus);
3. answers BLOCKED questions from the plan, or asks you;
4. spawns a `stage-reviewer`, or just runs the tests for logic-free stages;
5. routes blocking fixes and independent rechecks using the timing and context size of each agent,
6. commits with the implementer's list of changed files;
7. logs the stage, including the implementer's *Learned* line and the reviewer's *Rules out of date*;
8. pauses for your **owner check** when the stage made something you judge by eye visible for the first time.

At the end come a final review of the seams between stages, the gate, a `FIX` stage for whatever is left, a draft PR, and `/retro`.

### Why one stage at a time, unless the plan groups them

Parallel implementers in one working tree conflict: one agent's half-finished edit breaks the other's build, and parallel reviews of unfinished work review the wrong thing. Sequential stages also let each one read the previous stages' handoff notes, which describe what was actually built, and those win over the plan's prediction.

A parallel group from the plan is the exception, and it runs so that none of this applies. The first member works in the feature worktree, and every other member gets its own worktree at the group's base commit, prepared like the first. Each member is implemented, reviewed and committed in its own tree, so its build, tests and diff show only its stage. The orchestrator also refuses to commit a file outside the member's listed files. When all members are committed, it cherry-picks them onto the feature branch in the plan's order, which leaves one commit per stage as usual, and then runs every member's verify command on the combined tree. A cherry-pick conflict or a failing group check means the plan's proof of independence was wrong. The orchestrator then stops and shows you, and never resolves the conflict itself; `/workflow-review` counts it as a plan defect.

### Why Sonnet for some stages, never for reviews

Sonnet is the right tool when no judgment is left: wiring, resources, mechanical refactors, code whose design the plan fixes. The plan reviewer checks for each Sonnet stage that no visible choice remains. Reviews stay on Opus because a review's value is the defect it finds before later stages build on it, and missing one costs far more than the review.

### Why the cache rules

The orchestrator reuses an agent when the intervening task lasted less than four minutes without a pause, or the agent’s reported context was at most 120,000 tokens. These are estimates. Otherwise a fresh fixer or verifier gets the original base, relevant findings, handoff and verification evidence. Blocking items and changes needed downstream are handled immediately. Other suggestions can wait for the final `FIX` stage.

Raising the subagent cache to 1 hour sounds like the fix, but a replay of real runs showed it costs more (+1.1M units net): every cache write gets more expensive, and few turns sit in the 5–60 minute window it would rescue.

## The implementer and the reviewer

**`stage-implementer`** reads only its stage's sections of the plan, its dependencies' handoff notes and its *Read first* ranges. It writes the plan's tests first and watches them fail for the right reason, then implements, runs the verify command and writes a handoff note of at most 30 lines. It stops with BLOCKED instead of guessing when the plan is ambiguous or a choice would be visible to others.

**`stage-reviewer`** reads the stage diff and enough context around it, runs the verify command once, and checks correctness, plan fidelity, tests (would each one fail if the code were wrong?), docs, debt and privacy. Its final mode reviews the seams: contracts on both sides, duplicated helpers across stages, consistent naming and errors, and the gate.

## Tests

"Write tests" is the instruction that costs the most tokens for the least protection, when the tests are written from the same understanding as the code. In the measured pre-workflow build, about 20% of usage went into tests, while most product fixes came from tests against the real external system. So a new test needs an **independent oracle**: a real system, a real input's form, an owner decision, a promise in the docs, a fixed bug, a contract list, or a table of cases. The plan names each test with its source and its expected values, written before the code.

## The knowledge loop: `/retro`

Implementers end with a *Learned* line: a fact or trap that cost them searches or a failed run and that neither the plan nor a rule file had. Reviewers report rule statements the code now contradicts. At the finish, `/retro` proposes where each belongs:

- a `.claude/rules/<topic>.md` file with `paths:` frontmatter, which Claude Code loads automatically when an agent reads or edits a matching file, so the knowledge costs nothing until it's relevant;
- a folder's `CLAUDE.md` only for what holds for every file in that folder;
- the root `CLAUDE.md` only for traps that apply to every task, since it is read on every turn of every agent.

## The workflow loop: `/workflow-review`

`/retro` can't see what the workflow costs. `/workflow-review` can:

1. `analyze.py runs` lists sessions that ran `/write-plan` or `/execute-plan`, grouped by plan, across worktree transcript folders.
2. `analyze.py metrics` measures every agent from its transcript: turns, units, token split, peak context, cold rewrites and the gaps behind them, rounds and verdicts, duplicate reads, rule files loaded, errors, and command classes (build, test, gate, polling).
3. One Sonnet `workflow-analyst` per run investigates the expensive parts with `analyze.py timeline` and returns referenced evidence, never strategy. It also lists **escaped defects**: commits since the run finished that fix code it built (found by `git log` over the files the execution log lists), each with the check that should have caught it. *Why:* transcripts show what a review cost and what it caught, never what it missed; without this, every saving looks free.
4. The main session consolidates the evidence into ranked proposals (exact diff, expected saving, quality risk, verify metric) and checks the ledger: did the last review's changes deliver without more escaped defects, and was this idea already rejected?
5. You choose. Adopted changes and rejections both go into the ledger, so the next review starts from what is already known.

Research runs on Sonnet because extracting evidence from transcripts needs care, not judgment. The judgment (what to change, and whether it risks quality) stays with the strongest model, which holds only the short reports.

## Adapting: `/orchestrator-init`

The skills and agents ship with placeholders (`{{TEST_CMD}}`) and ADAPT blocks (the plan template's architecture checklist, the agents' *This machine* traps). `/orchestrator-init` fills them from your build files, CI and environment, and records the values in `.claude/orchestrator/profile.md`. Literal, project-specific instructions matter: an agent told "run the tests" searches for how; an agent given `npm test -- -t "<filter>" 2>&1 | tail -5` doesn't.

It also sets up the language server, because the plan reviewer and the implementer look up every caller of a member before it changes, and a text search misses calls through interfaces, aliases and re-exports. A Claude Code LSP plugin is only the wiring: it starts a server binary (`pyright-langserver`, `gopls`, `csharp-ls`) that has to be installed separately. So for each main language `/orchestrator-init` checks both parts, asks once with the exact commands, installs what you approve (the plugin at project scope by default), and after `/reload-plugins` compares `findReferences` with a Grep. The install commands go into `CLAUDE.md`, so an agent whose server is missing on another machine names the fix instead of quietly falling back to Grep, and says when callers came from Grep.

## Auditing and optimizing the context: `/restructure-docs`

A large codebase often has two problems at once. Documentation written for agents sits in files Claude Code never loads by itself, and some of it no longer matches the implementation. A per-project `X-GUIDE.md`, a `docs/` folder or a 30 KB root `CLAUDE.md` only gets read because an instruction tells an agent to find it, grep its headings and read a range. That happens in every session that needs it.

`/restructure-docs` is a one-time audit, not a text migration. It treats every instruction as a claim to verify. Implementation, tests, build configuration and CI establish observable behavior. Owner decisions and architectural records establish intended behavior. Where the two disagree, it reports the disagreement instead of picking one. It is owner-invoked, and it asks twice:

1. **Before reading anything**, it explains what it changes and what it doesn't, and asks whether to start. In the same question it asks where work costs the most or goes wrong most often. That answer, plus the skill's argument, decides where the audit looks hardest.
2. **After the read-only audit**, it writes the findings, the mapping, proposed skills, enforcement proposals and probe budgets to `audit.md` in the plans folder, outside the repository, and shows a summary. Nothing is written to the repository before the owner approves.

What it looks at:

- **Instruction sources in three groups.**
  - Files it may change: `CLAUDE.md` files, rules, agent-only guides, project skills, and the project facts inside the orchestrator's agents and skills.
  - Files it only reads and reports on: `CLAUDE.local.md`, settings and hooks, the profile, user configuration, auto memory, human docs and open plans.
  - Context that is injected every session, such as hook output and always-on plugin skills, which can contradict `CLAUDE.md`.
- **The change history.** `analyze_docs.py --history` lists the folder sets that change together most often. A recurring set is a kind of change the team makes again and again.
- **The code**, starting where the value is: the owner's answer, the claims in the documents, and those recurring changes. A list of areas (architecture, build and release, composition, contracts, security, traps) is a gap checklist, not a mandate. A convention seen once is a hypothesis; only verified facts become instructions.

How it judges a finding: correct, incorrect or outdated, contradictory, duplicated, unsupported or missing. It also uses three verdicts taken from practice and from Anthropic's guidance on large codebases:

- **procedure:** step-by-step instructions sitting in context files, paid for in every session. They move into a skill.
- **unenforced:** a `must` or `never` that a hook or deny rule could enforce, or a deny rule that matches nothing. It is proposed to the owner; settings are never edited.
- **obsolete workaround:** an instruction that compensates for a model or tool limit that may be gone. The owner decides, because such rules can hold back newer models.

Where things go:

- the root `CLAUDE.md`: pointers, critical traps and essential commands only;
- a folder `CLAUDE.md`: only where content is genuinely folder-wide, such as the folder's test command and traps;
- `.claude/rules/` with `paths:`: facts, constraints and conventions for a topic or feature, which may span folders. Each rule keeps its reason, so a later review can tell whether it still applies;
- **new project skills:** a checklist for each recurring kind of change (every file it touches, with earlier commits to copy from, checked against today's tree), and procedures such as release steps that move out of the root file;
- hooks and deny rules: proposals for the owner.

Human documentation stays. So do the orchestrator-managed sections of the root `CLAUDE.md` and the workflow logic of its skills and agents.

Each placement weighs what it costs in context:

- the root file and rules without `paths:` load in every session;
- a path-scoped rule stays loaded for the rest of the session once a matching file is opened;
- even agents that skip `CLAUDE.md`, like a cheap `Explore` scout, still load path-scoped rules.

So globs are kept narrow. Probe files, picked for each boundary, each shared file and a typical file for each recurring change, get a byte budget agreed with the owner.

Verification is layered:

- `check_rules.py` expands every glob (including brace groups) against `git ls-files`. It fails on dead globs, lists rules without `paths:` as loaded at launch with their size, lists files that load several rules, and flags probes over the budget.
- **Real loading:** a fresh `Explore` agent reads the probe files and reports which rules actually appeared in its context, compared with the simulation. The main session never reads probe files itself, because the rules would stay in its context for the rest of the run.
- `verify_move.py --base <commit>` reads the originals from the base commit, even for files edited in place or already removed. `loss --strict` is a gate for sections moved unchanged. `facts` lists identifiers, numbers and paths that disappeared from rewritten ones.
- An independent Opus reviewer works from `audit.md`, reads the originals with `git show`, and checks claims against the code itself. It is read-only, and the tree is checked to be unchanged afterwards. A finding that crosses the approval boundary goes back to the owner.

`split_docs.py` is an optional aid for moving a correct section without changing it. It refuses to leave a section without a home, and to overwrite an existing file that is not a source.

The work happens on a branch made from the default branch's commit, never on the default branch itself. It ends with a draft PR where the repository supports one. The report lists what the owner should decide (enforcement, obsolete workarounds, contradictions with personal or user configuration, workflow problems for `/workflow-review`) and the open plans that cite removed headings. It also says how to measure the result: `/workflow-review` after the next 2–3 executions compares what agents actually loaded with the probe totals.

If the repository is already well structured, the skill audits it and proposes targeted corrections instead of restructuring.

## Independent reviews

The optional `/codex-review` skill uses the provider that did not write the work. A Claude-authored change goes to the Codex CLI. A Codex-authored change goes to Claude Opus. The profile has separate switches for plans and full stages, both off by default. Existing reviews, tests and the final gate still apply.

A plan review reads the supplied plan and a detached checkout of the current commit. A branch review compares the current commit to its merge base with the chosen base ref. A stage review creates an unreferenced Git commit from a private copy of the index with current tracked edits and explicitly selected new files. The developer's branch, index and working files stay in place. Snapshot objects can remain in Git until garbage collection.

Each code reviewer gets a fresh worktree. The first looks for concrete failure cases and can write proof tests. If there are findings, a new session starts from the same snapshot and tries to disprove each one. Supply trusted setup and verification commands via `--prep` and `--verify` as JSON argument arrays. Test processes share the host. Use a trusted checkout and review which commands, credentials and services are available. Providers can receive repository content, history, plan text and test output. Local CLI session records support timeout recovery.

Use `--out` with a new path to keep a Markdown report. The first review is saved before the independent check starts. A timeout triggers a five-minute attempt to collect remaining findings from the same session. A missing, duplicate or failed verdict leaves the finding open. Partial results are marked INCOMPLETE and return a nonzero status. The fixer reproduces the findings locally before making changes.
