"""SQLite store for aligned question parts + mark-scheme rows."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from . import filenames, segment

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY,
    paper_key TEXT, syllabus TEXT, year INTEGER, session TEXT, paper TEXT, variant TEXT,
    qid TEXT, stem TEXT, question TEXT, marks INTEGER,
    ms_points TEXT, ms_guidance TEXT, ms_codes TEXT, ms_marks INTEGER,
    topic TEXT,
    UNIQUE(paper_key, qid)
);
CREATE TABLE IF NOT EXISTS ingest_log (
    paper_key TEXT PRIMARY KEY, qp TEXT, ms TEXT, parts INTEGER, rows INTEGER, aligned INTEGER
);
"""


def connect(db: Path) -> sqlite3.Connection:
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def ingest(folder: Path, db: Path, log=print) -> dict:
    con = connect(db)
    pairs, skipped = filenames.pair_papers(folder)
    totals = {"pairs": len(pairs), "aligned": 0, "skipped_files": len(skipped)}
    for qp, ms in pairs:
        try:
            parts = segment.parse_question_paper(qp.path)
            rows = segment.parse_mark_scheme(ms.path)
        except Exception as e:  # one broken PDF should not stop the run
            log(f"  ! {qp.key}: {e}")
            continue
        aligned = segment.align(parts, rows)
        for p, r in aligned:
            con.execute(
                """INSERT OR REPLACE INTO items
                (paper_key, syllabus, year, session, paper, variant, qid, stem, question, marks,
                 ms_points, ms_guidance, ms_codes, ms_marks)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (qp.key, qp.syllabus, qp.year, qp.session, qp.paper, qp.variant, p.qid, p.stem, p.text,
                 p.marks, json.dumps(r.points), json.dumps(r.guidance), json.dumps(r.codes), r.marks),
            )
        con.execute("INSERT OR REPLACE INTO ingest_log VALUES (?,?,?,?,?,?)",
                    (qp.key, str(qp.path), str(ms.path), len(parts), len(rows), len(aligned)))
        totals["aligned"] += len(aligned)
        flag = "" if parts and len(aligned) >= 0.6 * len(parts) else "   <- check this paper's layout"
        log(f"  {qp.label}: {len(parts)} parts, {len(rows)} MS rows, {len(aligned)} aligned{flag}")
    con.commit()
    for s in skipped:
        log(f"  skipped (name not recognised or no partner): {s.name}")
    return totals


def load_items(con: sqlite3.Connection, syllabus: str | None = None) -> list[dict]:
    q = "SELECT * FROM items" + (" WHERE syllabus=?" if syllabus else "") + " ORDER BY year, paper_key, id"
    out = []
    for r in con.execute(q, (syllabus,) if syllabus else ()):
        d = dict(r)
        for k in ("ms_points", "ms_guidance", "ms_codes"):
            d[k] = json.loads(d[k] or "[]")
        out.append(d)
    return out
