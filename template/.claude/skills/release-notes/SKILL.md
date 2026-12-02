---
name: release-notes
description: Draft user-facing release notes from Git history, verify the changes against the release tree and check the project's publication format.
argument-hint: "[version] [base..end] [destination]"
disable-model-invocation: true
---

Use `$ARGUMENTS` to identify the release. Draft only. Do not tag, push, publish or change version numbers.

## Choose the range

1. Inspect recent releases, tag conventions, manifests, existing notes and the release workflow. Follow the project's versioning and output conventions. Scope a monorepo release to the requested package, including shared changes that affect its users.
2. Honor an explicit range. Otherwise use the intended release commit (default `HEAD`). If a remote is configured, refresh its tags with `git fetch --tags <remote>` when available. Disclose stale or shallow history. Use `git describe --tags --abbrev=0 <end>` with the project's release tag pattern where applicable. For an already tagged release, start at its previous release. Verify ancestry with `git merge-base --is-ancestor <base> <end>`. If there is no matching tag, use the previous documented release commit. For a genuine first release use all reachable history. Ask if the baseline is ambiguous.
3. Use the supplied version or a confirmed release version. If unknown, draft under Unreleased. Preserve existing owner wording unless the evidence contradicts it.

## Identify what shipped

Read `git log --no-merges --format="%h %s%n%b" <range>` and `git log --first-parent --merges --oneline <range>`. Compare the endpoints with `git diff --stat <base> <end>`. For an initial release inspect `git ls-tree -r <end>` instead. Check changed public docs, UI text, command help, API contracts and tests at the release commit. Resolve uncertainty from the final diff. Keep an evidence list outside the public text.

Group commits by delivered outcome. Drop reverted changes, internal cleanup, test-only changes and fixes to intermediate versions of new features. Include new capabilities, breaking changes, migration steps, changed defaults, compatibility requirements, noticeable performance changes and fixes for symptoms users could encounter in the previous release. Put unclear claims in the report for the owner.

## Draft and verify

Use the audience's language and the project's exact public names. Lead with required actions and breaking changes, then features, changes and fixes. Describe observable behavior, limits and affected editions or platforms. Avoid hype, internal names and commit IDs unless the project requires links. If nothing changed for users, say so without inventing features.

Use the requested destination or the established release notes file. When neither exists, return a draft in chat. Respect the existing headings, locale, markup and channel length limits. Run the repository's non-publishing notes validator if available. Check the rendered text, diff and claims against the release tree. Report the range, version, destination, checks, omissions and unresolved questions separately from the notes.

For a standalone notes file, preview and validate the draft before handing it over. Use the same non-publishing check as CI first. Where no project validator exists, run:

```text
{{PYTHON}} .claude/skills/release-notes/check_notes.py "<notes file>"
```

Add `--bullet "•"` only for channels that supply their own bullets and take one note per line. Use `--limit <characters>` only for a known limit on rendered characters. Use `--json` to emit a JSON array for a line-based consumer. For a shared changelog check just the new entry, preserving the document's format.
