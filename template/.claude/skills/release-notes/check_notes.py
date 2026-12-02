"""Check one release's UTF-8 notes without publishing or rewriting them."""
import argparse
import json
from pathlib import Path
import re
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--bullet", help="channel-supplied bullet for one-note-per-line input")
    parser.add_argument("--limit", type=int, help="maximum rendered characters including bullets")
    parser.add_argument("--json", action="store_true", help="emit the list of notes for line-based channels")
    args = parser.parse_args()
    try:
        text = args.path.read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeError) as exc:
        parser.error(str(exc))
    if not text:
        parser.error("No release notes found")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    rendered = text
    if args.bullet is not None:
        for line in lines:
            if line.startswith(args.bullet + " ") or re.match(r"^[-*•+]\s", line):
                parser.error(f"The channel adds its own bullet: {line}")
        rendered = "\n".join(f"{args.bullet} {line}" for line in lines)
    if args.limit is not None and len(rendered) > args.limit:
        parser.error(f"Rendered length {len(rendered)} exceeds {args.limit} characters")
    print(json.dumps(lines, ensure_ascii=False) if args.json else rendered)
    print(f"{len(rendered)} rendered characters", file=sys.stderr)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
