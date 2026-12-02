"""Command line: python -m camprep <command> ...

  ingest   PAPERS_DIR             read qp/ms PDFs into camprep.db
  analyze  [--topics topics.json] find marking patterns -> out/analysis.json, out/report.md
  notes    [--topic NAME]         write full-marks notes per topic -> out/notes/
  search   "query"                find similar past question parts with their marking points
  grade    --item ID --answer TXT check an answer against a past mark scheme
  export   [--format chat|plain]  JSONL for fine-tuning your own model -> out/finetune.jsonl
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import grader, notes, patterns, store


def _items(args) -> list[dict]:
    con = store.connect(Path(args.db))
    items = store.load_items(con, args.syllabus)
    if not items:
        sys.exit("No items in the database yet. Run: python -m camprep ingest <papers folder>")
    return items


def cmd_ingest(args):
    print(f"Reading papers from {args.folder} ...")
    t = store.ingest(Path(args.folder), Path(args.db))
    print(f"Done: {t['pairs']} paper pairs, {t['aligned']} question parts matched to mark schemes.")


def _syllabuses(args) -> list[str]:
    if args.syllabus:
        return [args.syllabus]
    con = store.connect(Path(args.db))
    return [r[0] for r in con.execute("SELECT DISTINCT syllabus FROM items ORDER BY syllabus")]


def cmd_analyze(args):
    """Analyse each syllabus on its own: topics and phrases only make sense within one subject."""
    syls = _syllabuses(args)
    if not syls:
        sys.exit("No items in the database yet. Run: python -m camprep ingest <papers folder>")
    if args.topics and len(syls) > 1:
        sys.exit("--topics lists one subject's topics; add --syllabus CODE to say which subject it is for.")
    con = store.connect(Path(args.db))
    for syl in syls:
        items = store.load_items(con, syl)
        a = patterns.analyse(items, Path(args.topics) if args.topics else None, args.k)
        con.executemany("UPDATE items SET topic=? WHERE id=?", [(it["topic"], it["id"]) for it in items])
        con.commit()
        out = Path(args.out) / syl
        out.mkdir(parents=True, exist_ok=True)
        (out / "analysis.json").write_text(json.dumps(a, indent=2, default=str, ensure_ascii=False), encoding="utf-8")
        patterns.write_report(a, out / "report.md")
        print(f"{syl}: {a['n_items']} parts in {len(a['topics'])} topics -> {out / 'report.md'}")


def cmd_notes(args):
    done = 0
    con = store.connect(Path(args.db))
    for syl in _syllabuses(args):
        a_path = Path(args.out) / syl / "analysis.json"
        if not a_path.exists():
            continue
        print(f"{syl}:")
        a = json.loads(a_path.read_text(encoding="utf-8"))
        notes.write_notes(a, store.load_items(con, syl), Path(args.out) / syl / "notes", args.topic)
        done += 1
    if not done:
        sys.exit("Run analyze first.")


def cmd_search(args):
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity
    items = _items(args)
    docs = [f"{it['stem']} {it['question']} {' '.join(it['ms_points'])}" for it in items]
    vec = TfidfVectorizer(stop_words="english", ngram_range=(1, 2))
    X = vec.fit_transform(docs)
    sims = cosine_similarity(vec.transform([args.query]), X).ravel()
    for i in sims.argsort()[::-1][: args.n]:
        it = items[i]
        print(f"\n[{it['id']}] {it['paper_key']} {it['qid']}  ({it['marks']} marks, match {sims[i]:.2f})")
        print("  Q:", (it["stem"] + " " + it["question"]).strip()[:300])
        for p in it["ms_points"]:
            print("   -", p)


def cmd_grade(args):
    items = {it["id"]: it for it in _items(args)}
    it = items.get(args.item)
    if not it:
        sys.exit(f"No item {args.item}; use search to find ids.")
    r = grader.grade(args.answer, it["ms_points"], it["ms_guidance"], it["marks"])
    print(f"{it['paper_key']} {it['qid']}: about {r['estimated_marks']}/{r['out_of']}")
    for p in r["points"]:
        mark = "+" if p["hit"] else "-"
        extra = "" if p["hit"] else f"   (missing: {', '.join(p['missing_words'])})"
        print(f"  {mark} {p['point']}{extra}")
    for w in r["warnings"]:
        print("  !", w)


def cmd_export(args):
    items = _items(args)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "finetune.jsonl"
    sys_msg = ("You are a Cambridge examiner. Given a question part and its marks, list the marking points "
               "one per line with codes, then any allow/reject guidance.")
    n = 0
    with path.open("w", encoding="utf-8") as f:
        for it in items:
            if not it["ms_points"]:
                continue
            q = f"{(it['stem'] + ' ' + it['question']).strip()} [{it['marks']}]"
            a = "\n".join(it["ms_points"])
            if it["ms_codes"]:
                a += "\nMarks: " + " ".join(it["ms_codes"])
            if it["ms_guidance"]:
                a += "\nGuidance:\n" + "\n".join(it["ms_guidance"])
            meta = {"syllabus": it["syllabus"], "paper": it["paper_key"], "qid": it["qid"],
                    "year": it["year"], "marks": it["marks"], "topic": it.get("topic") or "",
                    "command_word": patterns.command_word(it["question"], it["ms_points"])}
            rec = ({"messages": [{"role": "system", "content": sys_msg}, {"role": "user", "content": q},
                                 {"role": "assistant", "content": a}], "meta": meta}
                   if args.format == "chat" else {"prompt": q, "completion": a, "meta": meta})
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n += 1
    print(f"Wrote {n} training examples -> {path}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="camprep", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default="camprep.db")
    ap.add_argument("--out", default="out")
    ap.add_argument("--syllabus", help="limit to one syllabus code, e.g. 9702")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("ingest"); s.add_argument("folder"); s.set_defaults(f=cmd_ingest)
    s = sub.add_parser("analyze"); s.add_argument("--topics"); s.add_argument("--k", type=int); s.set_defaults(f=cmd_analyze)
    s = sub.add_parser("notes"); s.add_argument("--topic"); s.set_defaults(f=cmd_notes)
    s = sub.add_parser("search"); s.add_argument("query"); s.add_argument("-n", type=int, default=5); s.set_defaults(f=cmd_search)
    s = sub.add_parser("grade"); s.add_argument("--item", type=int, required=True); s.add_argument("--answer", required=True); s.set_defaults(f=cmd_grade)
    s = sub.add_parser("export"); s.add_argument("--format", choices=["chat", "plain"], default="chat"); s.set_defaults(f=cmd_export)
    args = ap.parse_args(argv)
    args.f(args)


if __name__ == "__main__":
    main()
