#!/usr/bin/env python3
"""Chapter-based memory for SOP — a Muse adaptation of the memory
structure proven in Stira-KIRO (Stira Stage), itself the Kiro-native
expression of StiraCore's NXP Memory Layer.

Design: ~/memory/chapters/README.md

Three layers, in reading order:
  1. Core      SOUL.md / MEMORY.md — always in context, chapters never
               outrank it (KIRO版: 「物語が芯より上に立つことはない」)
  2. Position  a deterministic, rule-generated "where we are" block at
               the top of each book file. NO model is called; it is
               rebuilt from the chapters whenever one is added.
  3. Episodes  the chapters themselves — opened only when needed.

A chapter distills one episode into the fixed form:
  状況 (situation) → 判断 (decision) → 結果 (outcome) → 学び (lesson)
plus 葉 (knowledge leaves): atomic facts worth keeping on their own.

Storage: ~/memory/chapters/<book>.md (Markdown is the source of truth)
Index:   ~/memory/chapters/INDEX.md (rebuilt deterministically)

Commands:
  add <book> <chapter-file> [--date YYYY-MM-DD] [--title "<book title>"]
  position <book>     regenerate one book's position block
  index               rebuild INDEX.md from all books
  show <book>         print a book's position block only
"""

import argparse
import os
import re
import sys
from datetime import date

ROOT = os.path.expanduser("~/memory/chapters")
SECTIONS = ("状況", "判断", "結果", "学び", "葉")
POS_START = "<!-- POSITION:START -->"
POS_END = "<!-- POSITION:END -->"
CH_HEAD = re.compile(r"^## (CH-\d{8}-\d{2}) (.+)$", re.M)


def book_path(book):
    return os.path.join(ROOT, f"{book}.md")


def parse_chapters(text):
    """Return [{id, title, sections: {name: str}}] in file order."""
    chapters = []
    parts = re.split(r"(?m)^(## CH-\d{8}-\d{2} .+)$", text)
    for i in range(1, len(parts), 2):
        m = CH_HEAD.match(parts[i])
        body = parts[i + 1] if i + 1 < len(parts) else ""
        sections = {}
        subs = re.split(r"(?m)^### ", body)
        for sub in subs[1:]:
            name, _, rest = sub.partition("\n")
            name = name.strip()
            if name in SECTIONS:
                sections[name] = rest.strip()
        chapters.append({"id": m.group(1), "title": m.group(2).strip(),
                         "sections": sections})
    return chapters


def first_line(text):
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip().lstrip("- ").strip()
    return ""


def build_position(book, title, chapters):
    if not chapters:
        body = "_（章はまだない）_"
    else:
        last = chapters[-1]
        s = last["sections"]
        lines = [
            f"- **最終更新**: {last['id'][3:7]}-{last['id'][7:9]}-{last['id'][9:11]}（{last['id']}）",
            f"- **今どこ**: {last['title']} — {first_line(s.get('結果', ''))}",
            "- **判断の流れ（直近3章）**:",
        ]
        for ch in chapters[-3:]:
            lines.append(f"  - {ch['id']}: {first_line(ch['sections'].get('判断', ''))}")
        lines.append(f"- **直近の学び**: {first_line(s.get('学び', ''))}")
        leaves = [ln.strip() for ln in s.get("葉", "").splitlines() if ln.strip()]
        if leaves:
            lines.append("- **最新の葉**:")
            lines.extend(f"  {ln}" for ln in leaves)
        body = "\n".join(lines)
    return f"{POS_START}\n## 現在地（{title}）\n\n{body}\n{POS_END}"


def write_book(book, title, chapters_text, chapters):
    pos = build_position(book, title, chapters)
    text = f"# Book: {title}（`{book}`）\n\n{pos}\n\n---\n{chapters_text}"
    with open(book_path(book), "w", encoding="utf-8") as f:
        f.write(text)


def load_book(book):
    if not os.path.exists(book_path(book)):
        return None, "", []
    with open(book_path(book), encoding="utf-8") as f:
        text = f.read()
    m = re.match(r"# Book: (.+?)（", text)
    title = m.group(1) if m else book
    chapters = parse_chapters(text)
    return title, text, chapters


def chapters_text_of(text):
    idx = text.find("\n## CH-")
    return text[idx + 1:] if idx >= 0 else ""


def cmd_add(args):
    with open(args.chapter_file, encoding="utf-8") as f:
        raw = f.read()
    m = re.match(r"# (.+)\n", raw)
    if not m:
        print("chapter file must start with '# <title>'", file=sys.stderr)
        return 1
    ch_title = m.group(1).strip()
    sections = {}
    subs = re.split(r"(?m)^## ", raw)
    for sub in subs[1:]:
        name, _, rest = sub.partition("\n")
        if name.strip() in SECTIONS:
            sections[name.strip()] = rest.strip()
    missing = [s for s in SECTIONS[:4] if s not in sections]
    if missing:
        print(f"missing sections: {missing}", file=sys.stderr)
        return 1

    day = args.date or date.today().isoformat()
    ymd = day.replace("-", "")
    title, text, chapters = load_book(args.book)
    if title is None:
        title = args.title or args.book
        chapters_text = ""
        chapters = []
    else:
        chapters_text = chapters_text_of(text)
    seq = sum(1 for c in chapters if c["id"].startswith(f"CH-{ymd}")) + 1
    ch_id = f"CH-{ymd}-{seq:02d}"

    block = [f"## {ch_id} {ch_title}", ""]
    for name in SECTIONS:
        if name in sections:
            block += [f"### {name}", sections[name], ""]
    chapters_text = (chapters_text.rstrip() + "\n\n" if chapters_text else "") \
        + "\n".join(block).rstrip() + "\n"

    new_ch = {"id": ch_id, "title": ch_title, "sections": sections}
    write_book(args.book, title, chapters_text, chapters + [new_ch])
    rebuild_index()
    print(f"added {ch_id} to book '{args.book}' ({len(chapters) + 1} chapters)")
    return 0


def cmd_position(args):
    title, text, chapters = load_book(args.book)
    if title is None:
        print(f"no such book: {args.book}", file=sys.stderr)
        return 1
    write_book(args.book, title, chapters_text_of(text), chapters)
    print(f"position rebuilt for '{args.book}'")
    return 0


def rebuild_index():
    books = []
    for name in sorted(os.listdir(ROOT)):
        if name.endswith(".md") and name not in ("INDEX.md", "README.md"):
            book = name[:-3]
            title, _text, chapters = load_book(book)
            last = chapters[-1] if chapters else None
            books.append((book, title, len(chapters),
                          last["id"] if last else "-",
                          last["title"] if last else "（章なし）"))
    lines = ["# Chapters Index", "",
             "本（テーマ）ごとの章と現在地。読み順は 芯（SOUL/MEMORY）→ 現在地 → 章。",
             "形式と運用は `README.md`、生成は `~/workspace/tools/memory-chapters/chapters.py`。",
             ""]
    for book, title, n, last_id, last_title in books:
        lines.append(f"- **{title}** (`{book}.md`) — {n}章 / 最新 {last_id}「{last_title}」")
    with open(os.path.join(ROOT, "INDEX.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return books


def cmd_index(_args):
    books = rebuild_index()
    print(f"index rebuilt: {len(books)} books")
    return 0


def cmd_show(args):
    title, text, _ch = load_book(args.book)
    if title is None:
        print(f"no such book: {args.book}", file=sys.stderr)
        return 1
    m = re.search(re.escape(POS_START) + r"(.*?)" + re.escape(POS_END), text, re.S)
    print(m.group(1).strip() if m else "(no position block)")
    return 0


def main():
    os.makedirs(ROOT, exist_ok=True)
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("book")
    a.add_argument("chapter_file")
    a.add_argument("--date", default=None)
    a.add_argument("--title", default=None)
    for name in ("position", "show"):
        s = sub.add_parser(name)
        s.add_argument("book")
    sub.add_parser("index")
    args = p.parse_args()
    return {"add": cmd_add, "position": cmd_position,
            "index": cmd_index, "show": cmd_show}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
