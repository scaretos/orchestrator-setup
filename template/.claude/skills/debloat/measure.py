#!/usr/bin/env python3
"""Measure the Claude Code setup of this repository: what it weighs, what is used, what looks stale.

Read-only. Prints one short table per question; name sections to print only those:

  python .claude/skills/debloat/measure.py [--days 30] [weight] [growth] [use] [stale] [repeat] [long]

  weight  what loads in every session, and what reading one source file loads
  growth  size of each kind of file now, --days ago and at the last debloat
  use     from the session logs of the last --days: how often each rule loaded and reference file was
          opened, each skill and agent was started, and which hooks failed
  stale   names in backticks that occur nowhere in the tracked files any more, per file and line
  repeat  sentences that say the same in two files
  long    the longest paragraphs

These are leads, not verdicts: a name can be missing because it belongs to a library or to another repository,
and the load count of a file says nothing about a single paragraph in it.
"""
import argparse
import collections
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "restructure-docs"))
import check_rules  # noqa: E402  (the one copy of the paths: matcher)

# Names of Claude Code itself: never in the code, and not stale.
HARNESS = {"AskUserQuestion", "EnterWorktree", "ExitWorktree", "SendMessage", "SessionStart", "UserPromptSubmit",
           "PreToolUse", "PostToolUse", "ToolSearch", "ScheduleWakeup", "CronCreate"}


def source_files():
    """Use Git's text detection instead of assuming a language or directory layout."""
    paths = git("grep", "-Ilz", "-e", "", "--", ".", ":(exclude).claude/**")
    return [p for p in paths.split(chr(0)) if p and not p.lower().endswith((".md", ".mdx", ".rst", ".txt"))]



def git(*args):
    return subprocess.run(["git", "-c", "core.quotePath=false", *args], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout


def kind(path):
    if path.startswith(".claude/rules/"):
        return "rules"
    if path.startswith(".claude/reference/"):
        return "reference"
    if path.startswith(".claude/skills/"):
        return "skills"
    if path.startswith(".claude/"):
        return "agents, orchestrator"
    return "CLAUDE.md" if path.endswith("CLAUDE.md") else None


def setup_files():
    return [f for f in git("ls-files", "-co", "--exclude-standard", "--", "*.md").splitlines()
            if kind(f) and os.path.exists(f)]


def read(path):
    return Path(path).read_text(encoding="utf-8", errors="replace")


def kb(n):
    return f"{n / 1024:.1f}"


def projects_dirs():
    """The log folders of this repository and its worktrees, never of a repository whose name only starts alike."""
    main = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir").strip()).parent
    slug = re.sub(r"[^A-Za-z0-9]", "-", str(main))
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
    return slug, [d for d in base.glob(slug + "*") if d.name == slug or d.name.startswith(slug + "--claude-worktrees-")]


def weight(_):
    description = lambda f: sum(len(m.encode()) for m in re.findall(r"^description:.*$", read(f), re.M)[:1])
    files = setup_files()
    slug, dirs = projects_dirs()
    index = next((d / "memory" / "MEMORY.md" for d in dirs if d.name == slug), None)
    print("## Loads in every session (KB)")
    print(f"  root CLAUDE.md {kb(os.path.getsize('CLAUDE.md') if Path('CLAUDE.md').is_file() else 0)}")
    if index and index.exists():
        print(f"  memory index {kb(index.stat().st_size)}, behind it {len(list(index.parent.glob('*.md'))) - 1} notes, "
              f"{kb(sum(f.stat().st_size for f in index.parent.glob('*.md')) - index.stat().st_size)}")
    print(f"  descriptions of skills {kb(sum(description(f) for f in files if f.endswith('SKILL.md') and 'disable-model-invocation: true' not in read(f)))}"
          f", of agents {kb(sum(description(f) for f in files if f.startswith('.claude/agents/')))}")
    rules = {f: (os.path.getsize(f), check_rules.compile_globs(check_rules.parse_paths(read(f)) or []))
             for f in files if f.startswith(".claude/rules/")}
    folders = {os.path.dirname(f): os.path.getsize(f) for f in files if f.endswith("CLAUDE.md") and "/" in f}
    for f, (size, globs) in rules.items():
        if not globs:
            print(f"  {f} (no paths:) {kb(size)}")
    loads = []
    hits = collections.Counter()
    for f in source_files():
        mine = [r for r, (_, globs) in rules.items() if check_rules.matches({"globs": globs}, f)]
        hits.update(mine)
        loads.append((sum(rules[r][0] for r in mine) + sum(s for d, s in folders.items() if f.startswith(d + "/")), f, mine))
    loads.sort(reverse=True)
    sizes = [x[0] for x in loads] or [0]
    print(f"\n## Loads when one source file is read (KB): median {kb(sizes[len(sizes) // 2])}, "
          f"one in ten over {kb(sizes[len(sizes) // 10])}, most {kb(sizes[0])}")
    for size, f, mine in loads[:8]:
        print(f"  {kb(size):>6}  {f}  <- " + ", ".join(Path(r).stem for r in mine))
    print("\n## Rules by size (KB, source files they load for)")
    for r, (size, _) in sorted(rules.items(), key=lambda x: -x[1][0])[:15]:
        print(f"  {kb(size):>6} {hits[r]:>4}  {r}")


def growth(args):
    print("## Growth (KB)")
    last = git("log", "-1", "--format=%H %cs", "--grep=^Debloat:").split()
    rows = [("now", "")]
    past = git("rev-list", "-1", f"--before={args.days} days ago", "HEAD").strip()
    if past:
        rows.append((f"{args.days} days ago", past))
    if last:
        rows.append((f"last debloat, {last[1]}", last[0]))
    for label, commit in rows:
        total = collections.Counter()
        if commit:
            for line in git("ls-tree", "-r", "-l", commit).splitlines():
                meta, path = line.split("\t", 1)
                if path.endswith(".md") and kind(path) and meta.split()[3].isdigit():
                    total[kind(path)] += int(meta.split()[3])
        else:
            for f in setup_files():
                total[kind(f)] += len(read(f).encode())
        print(f"  {label}: " + ", ".join(f"{k} {v // 1024}" for k, v in sorted(total.items())) + f" = {sum(total.values()) // 1024}")
    if not last:
        print("  no earlier debloat found")


def scan(path):
    """Usage signals of one session log."""
    loaded, opened, skills, agents, failed = (collections.Counter() for _ in range(5))
    try:
        lines = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return loaded, opened, skills, agents, failed
    with lines:
        for line in lines:
            if not ('"nested_memory"' in line or '"tool_use"' in line or "hook_non_blocking_error" in line
                    or "hook_blocking_error" in line or "<command-name>" in line):
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict):
                continue
            a = entry.get("attachment") or {}
            if a.get("type") == "nested_memory":
                loaded[setup_name(a.get("path") or "")] += 1
            elif a.get("type") == "hook_blocking_error":
                failed[("caught", hook_script(json.dumps(a)))] += 1
            elif a.get("type") == "hook_non_blocking_error":
                failed[("failed", hook_script(str(a.get("command"))), (entry.get("timestamp") or "")[:10])] += 1
            content = (entry.get("message") or {}).get("content")
            if isinstance(content, str):
                skills.update(re.findall(r"<command-name>/?([\w:-]+)</command-name>", content))
                continue
            for block in content if isinstance(content, list) else []:
                if not isinstance(block, dict) or block.get("type") != "tool_use":
                    continue
                data = block.get("input") or {}
                if block.get("name") == "Skill":
                    skills[data.get("skill")] += 1
                elif block.get("name") in ("Agent", "Task"):
                    agents[data.get("subagent_type") or "general-purpose"] += 1
                elif block.get("name") in ("Read", "Grep", "Bash", "PowerShell"):
                    text = json.dumps(data).replace("\\\\", "/").replace("\\", "/")
                    for m in set(re.findall(r"(\.claude/(?:rules|reference)/[\w./-]+\.md|memory/[\w-]+\.md)", text)):
                        opened[m] += 1
    return loaded, opened, skills, agents, failed


def hook_script(text):
    m = re.search(r"([\w-]+\.(?:cjs|js|ps1|py|sh))", text)
    return m.group(1) if m else "unknown hook"


def setup_name(path):
    path = path.replace("\\", "/")
    m = re.search(r"\.claude/(?:rules|reference)/.*$", path)
    if m:
        return m.group(0)
    return "/".join(path.split("/")[-2:])


def use(args):
    slug, dirs = projects_dirs()
    since = time.time() - args.days * 86400
    logs = [f for d in dirs for f in d.rglob("*.jsonl") if f.stat().st_mtime > since]
    if not logs:
        print("## No recent session logs found. Usage unknown.")
        return
    total = [collections.Counter() for _ in range(5)]
    with ProcessPoolExecutor(4) as pool:
        for result in pool.map(scan, map(str, logs), chunksize=8):
            for t, r in zip(total, result):
                t.update(r)
    loaded, opened, skills, agents, failed = total
    files = setup_files()
    print(f"## Use in the last {args.days} days ({len(logs)} session and agent logs)")
    print("  rules: loaded, named in a read or search, KB, KB loaded in all at today's size")
    rules = [f for f in files if f.startswith(".claude/rules/")]
    for f in sorted(rules, key=lambda f: -loaded[f] * os.path.getsize(f)):
        size = os.path.getsize(f)
        print(f"  {loaded[f]:>5} {opened[f]:>4} {kb(size):>6} {loaded[f] * size // 1024:>6}  {f[len('.claude/rules/'):]}")
    for f in (f for f in files if f.startswith(".claude/reference/")):
        print(f"  named {opened[f]:>3}  {f}")
    print("  skills started: " + ", ".join(
        f"{s} {skills[s]}" for s in sorted({Path(f).parent.name for f in files if f.endswith("SKILL.md")}, key=lambda s: -skills[s])))
    names = {(re.search(r"^name:\s*(\S+)", read(f), re.M) or [0, Path(f).stem])[1] for f in files if f.startswith(".claude/agents/")}
    print("  agents started: " + ", ".join(f"{a} {agents[a]}" for a in sorted(names, key=lambda a: -agents[a])))
    notes = next((d / "memory" for d in dirs if d.name == slug), None)
    if notes and notes.exists():
        never = [f.name for f in notes.glob("*.md") if f.name != "MEMORY.md" and not opened["memory/" + f.name]]
        print(f"  memory notes no tool opened ({len(never)}; Claude Code can recall one by itself): " + ", ".join(sorted(never)))
    caught = collections.Counter({k[1]: v for k, v in failed.items() if k[0] == "caught"})
    print("  hooks that stopped a mistake: " + (", ".join(f"{k} {v}" for k, v in caught.most_common()) or "none"))
    for k, v in sorted((x for x in failed.items() if x[0][0] == "failed"), key=lambda x: -x[1])[:5]:
        print(f"  hook failed {v}x on {k[2]}: {k[1]}")


def stale(_):
    tracked = git("ls-files", "-co", "--exclude-standard").splitlines()
    names = {p for f in tracked for p in (f, os.path.basename(f), Path(f).stem)}
    words = set()
    for f in source_files():
        if Path(f).is_file():
            words.update(re.findall(r"[A-Za-z_][A-Za-z0-9_]{3,}", read(f)))
    print("## Names that occur nowhere in the tracked files (check each before calling it stale)")
    for f in setup_files():
        found = collections.OrderedDict()
        for number, line in enumerate(read(f).splitlines(), 1):
            for span in re.findall(r"`([^`]+)`", line):
                # Heuristic: Pascal case with a second capital, no XML or URL around it.
                if re.search(r"[<>&=:/\\ ]", span) or span in names:
                    continue
                for word in re.findall(r"\b[A-Z][a-z0-9]+(?:[A-Z][A-Za-z0-9]*)+\b", span):
                    if word not in words and word not in names and word not in HARNESS and not any(w.startswith(word) for w in (words if span.endswith("*") else ())):
                        found.setdefault(word, number)
            for path in re.findall(r"`([\w.-]+(?:/[\w.-]+)+\.[\w-]+)`", line):
                if not any(t == path or t.endswith("/" + path) for t in tracked):
                    found.setdefault(path, number)
        if found:
            print(f"  {f}: " + ", ".join(f"{w} ({n})" for w, n in found.items()))


def sentences(text):
    text = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)
    for number, line in enumerate(text.splitlines(), 1):
        for s in re.split(r"(?<=[.;:])\s+", line):
            words = re.findall(r"[\w.]+", s.lower())
            if len(words) >= 9:
                yield number, s.strip(" -*|"), {tuple(words[i:i + 4]) for i in range(len(words) - 3)}


def repeat(_):
    where = collections.defaultdict(list)
    items = []
    for f in setup_files():
        for _, s, grams in sentences(read(f)):
            items.append((f, s, grams))
            for g in grams:
                where[g].append(len(items) - 1)
    pairs = collections.Counter()
    for ids in where.values():
        ids = sorted(set(ids))
        if len(ids) <= 12:  # a phrase in more places than that is ordinary wording
            pairs.update((a, b) for i, a in enumerate(ids) for b in ids[i + 1:] if items[a][0] != items[b][0])
    print("## Said in two files")
    groups = collections.OrderedDict()  # the first item of a pair stands for every place that says the same
    first = {}
    for (a, b), n in sorted(pairs.items(), key=lambda x: (-x[1], x[0])):
        if n >= 0.6 * min(len(items[a][2]), len(items[b][2])):
            root = first.setdefault(a, first.get(b, a))
            first[b] = root
            groups.setdefault(root, {items[root][0]: 0}).update({items[a][0]: 0, items[b][0]: 0})
    for root, places in list(groups.items())[:30]:
        print(f"  {' | '.join(places)}: {items[root][1][:150]}")
    print(f"  {len(groups)} in all" if groups else "  none")


def longest(_):
    print("## Longest paragraphs that load by themselves (characters)")
    rows = [(len(line), f, n, line) for f in setup_files() if kind(f) in ("rules", "CLAUDE.md")
            for n, line in enumerate(read(f).splitlines(), 1)]
    for size, f, n, line in sorted(rows, reverse=True)[:25]:
        print(f"  {size:>5}  {f}:{n}  {line[:70]}")


SECTIONS = {"weight": weight, "growth": growth, "use": use, "stale": stale, "repeat": repeat, "long": longest}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=int, default=30, help="how far back use and growth look (default 30)")
    parser.add_argument("sections", nargs="*", metavar="section", help=", ".join(SECTIONS))
    args = parser.parse_args()
    unknown = [s for s in args.sections if s not in SECTIONS]
    if unknown:
        parser.error(f"unknown section {unknown[0]}")
    root = git("rev-parse", "--show-toplevel").strip()
    if not root:
        sys.exit("not a git repository")
    os.chdir(root)
    for name in args.sections or SECTIONS:
        SECTIONS[name](args)
        print()


if __name__ == "__main__":
    main()
