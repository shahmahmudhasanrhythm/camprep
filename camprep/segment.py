"""Turn question-paper and mark-scheme PDFs into structured question parts.

Question ids are normalised to the mark-scheme style: 1, 1(a), 1(a)(i).

Handles the layouts found in Cambridge papers:
  - structured papers with [n] marks after each part
  - multiple-choice papers (no [n]; the mark scheme is a letter per question)
  - mark-scheme tables with 3-5 columns (Question | Answer | Marks | Partial Marks | Guidance),
    where only the first row of each question carries the question number
  - pages printed sideways (older specimen mark schemes)
"""
from __future__ import annotations

import io
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import pdfplumber

# ---------------------------------------------------------------- text clean-up

_NOISE = [
    re.compile(r"©\s*(UCLES|Cambridge University Press).*", re.I),
    re.compile(r"\[\s*Turn over\s*\]?", re.I),
    re.compile(r"DO NOT WRITE (IN THIS MARGIN|OUTSIDE THE BOX)", re.I),
    re.compile(r"^\s*BLANK PAGE\s*$", re.I),
    re.compile(r"^\s*PUBLISHED\s*$"),
    re.compile(r"Cambridge (International|Assessment|IGCSE|O Level).*(Mark Scheme|Level).*", re.I),
    re.compile(r"Page \d+ of \d+", re.I),
    re.compile(r"\b\d{4}/\d{2}/[A-Z]/[A-Z]/\d{2}\b"),       # 9702/22/M/J/23
    re.compile(r"\b\d{2}_\d{4}_\d{2}_\d{4}_[\d.]+\w?\b"),   # 06_0620_11_2024_1.17
    re.compile(r"\*\d{10}\*"),                              # candidate barcode number
]
_DOTS = re.compile(r"(\.\s?){4,}|_{4,}")
_MARKS = re.compile(r"\[\s*(\d{1,2})\s*\]\s*$")
# mark codes: B1 M1 A1 C1, also *M1, DM1, B1FT, M1A1, B2
_CODE = re.compile(r"(?<![A-Za-z])\*?D?([BMACP])(\d)(?:FT|ft|f)?(?![a-z\d])")
_TRAILING_CODES = re.compile(r"((?:\s+\*?D?[BMACP]\d(?:FT|ft)?)+)\s*$")
_LABEL = re.compile(r"^M\d{1,2}\s+(?=\S)")                     # chemistry "M1 text" point labels
_GUIDANCE = re.compile(
    r"^\s*(allow|accept|ignore|reject|do not (allow|accept|credit)|dna|not\b|note|max\b|"
    r"ecf|owtte|award|condone|credit|if\b|must|mark|apply|units? (required|must|needed))", re.I)

# PDFs set in the Symbol font put maths signs in the private-use area (U+F020-U+F0FF).
_SYMBOL = {0xF02B: "+", 0xF02D: "−", 0xF03D: "=", 0xF03C: "<", 0xF03E: ">", 0xF0B4: "×", 0xF0B8: "÷",
           0xF0A3: "≤", 0xF0B3: "≥", 0xF0B1: "±", 0xF0B9: "≠", 0xF0BB: "≈", 0xF0D6: "√", 0xF0A5: "∞",
           0xF0B0: "°", 0xF0AE: "→", 0xF0DE: "⇒", 0xF0DB: "⇔", 0xF0B6: "∂", 0xF0F2: "∫", 0xF0E5: "∑",
           0xF070: "π", 0xF071: "θ", 0xF061: "α", 0xF062: "β", 0xF067: "γ", 0xF064: "δ", 0xF044: "Δ",
           0xF06C: "λ", 0xF06D: "μ", 0xF073: "σ", 0xF057: "Ω", 0xF077: "ω", 0xF066: "φ", 0xF072: "ρ",
           0xF0A2: "′", 0xF0A0: " ", 0xF020: " ", 0xF0D7: "·", 0xF0CE: "∈", 0xF0C6: "∅"}
_PUA = re.compile("[-]")

# Text that is part of every paper's furniture rather than a question.
_BACK_MATTER = re.compile(
    r"Permission to reproduce items where third-party|Every reasonable effort has been made by the publisher|"
    r"is part of Cambridge University Press|To avoid the issue of disclosure of answer-related|"
    r"^\s*Additional page\s*$|If you use the following lined page|^\s*The Periodic Table of Elements", re.I)
_INSTRUCTION = re.compile(
    r"^\s*(INSTRUCTIONS|INFORMATION|Additional materials?:?|You will need:?)\b|"
    r"\b(black or dark blue pen|HB pencil|erasable pen|correction fluid|bar ?codes?|soft pencil|"
    r"Write your name, centre number|Answer all questions|multiple choice answer sheet|"
    r"Write your answers? (to each question )?in the space provided|"
    r"If additional space is needed|question number\(?s\)? must be clearly shown|"
    r"total mark for this paper is|number of marks for each question|"
    r"This document has \d+ pages|You should show all your working|"
    r"You must show all necessary working|Calculators? (must not|may) be used|You may use a calculator|"
    r"Blank pages are indicated|Electronic calculators|This document consists of|"
    r"Each correct answer will score|Any rough working|four possible answers)\b", re.I)


def fix_symbols(text: str) -> str:
    text = text.translate(_SYMBOL)
    return _PUA.sub("", text)        # drop any private-use glyph we can't map


def clean_line(line: str, drop_bare_numbers: bool = True) -> str:
    line = fix_symbols(line)
    for rx in _NOISE:
        line = rx.sub("", line)
    if drop_bare_numbers and re.fullmatch(r"\s*\d{1,2}\s*", line):
        return ""
    line = _DOTS.sub(" ", line)
    return re.sub(r"\s+", " ", line).strip()


def norm_qid(raw: str) -> str:
    return re.sub(r"\s+", "", raw).lower().replace("–", "-")


ROMAN = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x"]

# ---------------------------------------------------------------- pages


def _rotated_page(path: Path, index: int, angle: int):
    """Return page `index` turned upright, or None if pypdf is unavailable."""
    try:
        import pypdf
    except ImportError:
        return None
    w = pypdf.PdfWriter()
    w.add_page(pypdf.PdfReader(str(path)).pages[index])
    w.pages[0].rotate(angle)
    buf = io.BytesIO()
    w.write(buf)
    buf.seek(0)
    return pdfplumber.open(buf).pages[0]


def pdf_pages(path: Path) -> list:
    """Pages ready for text extraction: sideways pages turned upright, stray rotated text removed."""
    out = []
    for i, pg in enumerate(pdfplumber.open(path).pages):
        chars = pg.chars
        sideways = [c for c in chars if not c.get("upright", True)]
        if chars and len(sideways) > 0.5 * len(chars):
            b = Counter(1 if c["matrix"][1] > 0 else -1 for c in sideways).most_common(1)[0][0]
            turned = _rotated_page(path, i, 90 if b > 0 else 270)
            if turned is not None:
                pg = turned
        # drop vertical margin text (it reads backwards), keep everything else
        out.append(pg.filter(lambda o: o.get("object_type") != "char" or o.get("upright", True)))
    return out


# ---------------------------------------------------------------- data model


@dataclass
class QPart:
    qid: str
    text: str = ""
    marks: int | None = None
    stem: str = ""          # text of the parent question / part that sets the context


@dataclass
class MSRow:
    qid: str
    points: list[str] = field(default_factory=list)     # creditworthy answer lines
    guidance: list[str] = field(default_factory=list)   # allow / reject / ignore ...
    codes: list[str] = field(default_factory=list)      # B1, M1, A1, C1 ...
    marks: int | None = None


# ---------------------------------------------------------------- question paper

_Q_START = re.compile(r"^(\d{1,2})(?:\s+|$)(?:\(([a-z])\)\s*)?(?:\(([ivx]+)\)\s*)?(.*)$")
_P_START = re.compile(r"^\(([a-z]|[ivx]+)\)\s*(?:\(([ivx]+)\)\s*)?(.*)$")
_OPTIONS = re.compile(r"(?:^|\s)A\s.+\sB\s.+\sC\s.+\sD\s", re.S)


def _qp_lines(path: Path) -> list[str]:
    lines: list[str] = []
    for page in pdf_pages(path):
        raw = (page.extract_text() or "").splitlines()
        # the first line of a page is its page number; other bare numbers may be question numbers
        if raw and re.fullmatch(r"\s*\d{1,2}\s*", raw[0]):
            raw = raw[1:]
        lines.extend(clean_line(l, drop_bare_numbers=False) for l in raw)
    lines = [l for l in lines if l]
    end = next((i for i, l in enumerate(lines) if _BACK_MATTER.search(l)), len(lines))
    lines = [l for l in lines[:end] if not _INSTRUCTION.search(l)]
    # skip the cover: start at the first "1 ..." line that is not a duration like "1 hour 15 minutes"
    start = next((i for i, l in enumerate(lines)
                  if re.match(r"^1(\s+\S|$)", l) and not re.match(r"^1\s+hours?\b", l, re.I)), 0)
    return lines[start:]


def parse_question_paper(path: Path) -> list[QPart]:
    lines = _qp_lines(path)
    has_marks = any(_MARKS.search(l) for l in lines)

    parts: dict[str, QPart] = {}
    order: list[str] = []
    q, letter, roman = 0, "", ""

    def cur_id() -> str:
        return f"{q}" + (f"({letter})" if letter else "") + (f"({roman})" if roman else "")

    def marked_in(qn: int) -> bool:
        return any(parts[k].marks is not None for k in order if re.match(rf"^{qn}(\(|$)", k))

    def touch(text: str = "") -> QPart:
        qid = cur_id()
        if qid not in parts:
            parts[qid] = QPart(qid)
            order.append(qid)
        if text:
            parts[qid].text = (parts[qid].text + " " + text).strip()
        return parts[qid]

    for line in lines:
        m = _Q_START.match(line)
        bare = m is not None and m.group(4) == "" and not m.group(2)
        # a new question: next number, and (on marked papers) the previous question has been marked,
        # so numbers inside diagrams or tables are not mistaken for questions
        if m and int(m.group(1)) == q + 1 and (q == 0 or not has_marks or marked_in(q)) \
                and not (bare and not has_marks):
            q, letter, roman = int(m.group(1)), m.group(2) or "", m.group(3) or ""
            line = m.group(4)
        else:
            p = _P_START.match(line)
            if p and has_marks:
                tok = p.group(1)
                is_letter = (len(tok) == 1 and tok not in "ivx") or (tok == "i" and letter == "h") \
                    or (tok in ("v", "x") and letter in ("u", "w"))
                if is_letter:
                    letter, roman = tok, p.group(2) or ""
                else:
                    roman = tok
                line = p.group(3)
        if q == 0:
            continue
        mk = _MARKS.search(line)
        if mk:
            line = _MARKS.sub("", line).strip()
        part = touch(line)
        if mk:
            part.marks = int(mk.group(1))

    if not has_marks:      # multiple choice: every question is worth one mark
        for qid in order:
            parts[qid].marks = 1

    for qid in order:      # stems: text of unmarked ancestors gives context to each marked part
        anc = [a for a in order if qid != a and qid.startswith(a) and parts[a].marks is None]
        parts[qid].stem = " ".join(parts[a].text for a in anc if parts[a].text)
    return [parts[q] for q in order if parts[q].marks is not None]


# ---------------------------------------------------------------- mark scheme

_ROW_ID = re.compile(r"^(\d{1,2}(?:\s*\([a-z]\))?(?:\s*\([ivx]+\))?(?:\s*[-–]\s*\([ivx]+\))?)(?=\s|$)")
_HEADERS = {"question": "question", "answer": "answer", "answers": "answer", "marks": "marks",
            "mark": "marks", "partial marks": "partial", "partial": "partial", "guidance": "guidance",
            "additional guidance": "guidance", "notes": "guidance"}


def _build_row(qid: str, answer_lines: list[str], mark_cells: list[str], guidance: list[str],
               codes_in_answer: bool) -> MSRow:
    row = MSRow(norm_qid(qid))
    for raw in answer_lines:
        l = clean_line(raw)
        if not l:
            continue
        l = _LABEL.sub("", l)                 # "M1 shared pair of electrons" -> the point itself
        if codes_in_answer:                   # text layout: codes sit at the end of the line
            t = _TRAILING_CODES.search(l)
            if t:
                row.codes += ["".join(c) for c in _CODE.findall(t.group(1))]
                l = l[: t.start()].strip(" ;,")
        if l:
            (row.guidance if _GUIDANCE.match(l) else row.points).append(l)
    for g in guidance:
        g = clean_line(g)
        if g:
            row.guidance.append(g)
    numbers = 0
    for mc in mark_cells:
        mc = mc or ""
        found = _CODE.findall(mc)
        row.codes += [a + b for a, b in found]
        if not found:
            numbers += sum(int(n) for n in re.findall(r"\b(\d{1,2})\b", mc))
    if row.codes:
        row.marks = sum(int(c[1]) for c in row.codes)
    elif numbers:
        row.marks = numbers
    return row


def _rows_from_tables(path: Path) -> list[MSRow]:
    acc: dict[str, dict] = {}
    order: list[str] = []
    labels: list[str] | None = None
    cur: str | None = None
    for page in pdf_pages(path):
        for table in page.extract_tables() or []:
            for raw_row in table:
                cells = [(c or "").strip() for c in raw_row if c is not None]
                if not any(cells):
                    continue
                names = [_HEADERS.get(re.sub(r"\s+", " ", c).lower()) for c in cells if c]
                if "question" in names and "answer" in names:
                    labels = [n for n in names if n]
                    continue
                if not labels:
                    continue
                first = cells[0].replace("\n", "")
                if len(cells) == len(labels) and _ROW_ID.fullmatch(first.strip()):
                    cur = norm_qid(first)
                    fields = dict(zip(labels, cells))
                elif len(cells) == len(labels) and not first.strip() and cur:
                    fields = dict(zip(labels, cells))
                elif len(cells) == len(labels) - 1 and cur:
                    fields = dict(zip(labels[1:], cells))
                else:
                    continue
                if cur not in acc:
                    acc[cur] = {"answer": [], "marks": [], "guidance": []}
                    order.append(cur)
                a = acc[cur]
                a["answer"] += fields.get("answer", "").splitlines()
                a["marks"] += [fields.get("marks", ""), fields.get("partial", "")]
                a["guidance"] += fields.get("guidance", "").splitlines()
    return [_build_row(q, acc[q]["answer"], acc[q]["marks"], acc[q]["guidance"], False) for q in order]


def _rows_from_text(path: Path) -> list[MSRow]:
    rows: list[MSRow] = []
    cur_id, buf, last_q = None, [], 0
    for page in pdf_pages(path):
        for raw in (page.extract_text() or "").splitlines():
            l = clean_line(raw, drop_bare_numbers=False)
            if not l:
                continue
            m = _ROW_ID.match(l)
            if m:
                qn = int(re.match(r"\d+", m.group(1)).group())
                if last_q <= qn <= last_q + 1 and ("(" in m.group(1) or len(l.split()) > 1):
                    if cur_id:
                        rows.append(_build_row(cur_id, buf, [], [], True))
                    cur_id, buf, last_q = m.group(1), [l[m.end():].strip()], qn
                    continue
            if cur_id and not re.match(r"^(total\b|\d{1,2}$)", l, re.I):
                buf.append(l)
    if cur_id:
        rows.append(_build_row(cur_id, buf, [], [], True))
    return rows


def parse_mark_scheme(path: Path) -> list[MSRow]:
    rows = _rows_from_tables(path)
    if len(rows) < 3 or sum(1 for r in rows if r.points) < 0.5 * len(rows):
        text_rows = _rows_from_text(path)
        if sum(1 for r in text_rows if r.points) > sum(1 for r in rows if r.points):
            rows = text_rows
    merged: dict[str, MSRow] = {}
    for r in rows:
        if r.qid in merged:
            m = merged[r.qid]
            m.points += r.points
            m.guidance += r.guidance
            m.codes += r.codes
            m.marks = (m.marks or 0) + (r.marks or 0) or None
        else:
            merged[r.qid] = r
    return list(merged.values())


# ---------------------------------------------------------------- alignment


def _expand_range(qid: str) -> list[str]:
    """1(b)(i)-(ii) -> [1(b)(i), 1(b)(ii)]"""
    m = re.match(r"^(.*)\(([ivx]+)\)-\(([ivx]+)\)$", qid)
    if not m or m.group(2) not in ROMAN or m.group(3) not in ROMAN:
        return [qid]
    a, b = ROMAN.index(m.group(2)), ROMAN.index(m.group(3))
    return [f"{m.group(1)}({ROMAN[i]})" for i in range(a, b + 1)]


def _mcq_point(part: QPart, row: MSRow) -> None:
    """Turn a bare answer letter into 'Answer D: <option text>' when the option can be found."""
    if len(row.points) != 1 or not re.fullmatch(r"[A-D]", row.points[0]):
        return
    letter = row.points[0]
    m = re.search(rf"(?:^|\s){letter}\s+(.+?)(?=\s[A-D]\s|$)", part.text)
    row.points = [f"Answer {letter}" + (f": {m.group(1).strip()}" if m else "")]


def align(parts: list[QPart], rows: list[MSRow]) -> list[tuple[QPart, MSRow]]:
    by_id: dict[str, MSRow] = {}
    for r in rows:
        for q in _expand_range(r.qid):
            by_id.setdefault(q, r)
    out = []
    for p in parts:
        r = by_id.get(p.qid)
        if r is None:   # the scheme sometimes marks a whole part where the paper has sub-parts
            r = by_id.get(re.sub(r"\([ivx]+\)$", "", p.qid))
        if r is None:   # or marks sub-parts where the paper's text has no letter we could read
            r = by_id.get(re.sub(r"\(.*$", "", p.qid))
        if r is not None:
            _mcq_point(p, r)
            out.append((p, r))
    return out
