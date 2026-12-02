"""Turn question-paper and mark-scheme PDFs into structured question parts.

Question ids are normalised to the mark-scheme style: 1, 1(a), 1(a)(i).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import pdfplumber

# ---------------------------------------------------------------- utilities

_NOISE = [
    re.compile(r"©\s*UCLES.*", re.I),
    re.compile(r"\[\s*Turn over\s*\]?", re.I),
    re.compile(r"DO NOT WRITE (IN THIS MARGIN|OUTSIDE THE BOX)", re.I),
    re.compile(r"^\s*BLANK PAGE\s*$", re.I),
    re.compile(r"^\s*\d{1,2}\s*$"),                       # bare page numbers
    re.compile(r"Cambridge (International|Assessment).*", re.I),
    re.compile(r"Page \d+ of \d+", re.I),
    re.compile(r"\b\d{4}/\d{2}/[A-Z]/[A-Z]/\d{2}\b"),     # 9702/22/M/J/23
]
_DOTS = re.compile(r"(\.\s?){4,}|_{4,}")
_MARKS = re.compile(r"\[\s*(\d{1,2})\s*\]\s*$")
_CODE = re.compile(r"\b([BMACP])(\d)\b")
_GUIDANCE = re.compile(
    r"^\s*(allow|accept|ignore|reject|do not (allow|accept|credit)|dna|not\b|note|max\b|"
    r"ecf|owtte|award|condone|credit|if\b|must|mark|apply|units? (required|must|needed))", re.I)


def pdf_pages(path: Path) -> list[pdfplumber.page.Page]:
    pdf = pdfplumber.open(path)
    return pdf.pages


# PDFs set in the Symbol font put maths signs in the private-use area (U+F020-U+F0FF).
_SYMBOL = {0xF02B: "+", 0xF02D: "−", 0xF03D: "=", 0xF03C: "<", 0xF03E: ">", 0xF0B4: "×", 0xF0B8: "÷",
           0xF0A3: "≤", 0xF0B3: "≥", 0xF0B1: "±", 0xF0B9: "≠", 0xF0BB: "≈", 0xF0D6: "√", 0xF0A5: "∞",
           0xF0B0: "°", 0xF0AE: "→", 0xF0DE: "⇒", 0xF0DB: "⇔", 0xF0B6: "∂", 0xF0F2: "∫", 0xF0E5: "∑",
           0xF070: "π", 0xF071: "θ", 0xF061: "α", 0xF062: "β", 0xF067: "γ", 0xF064: "δ", 0xF044: "Δ",
           0xF06C: "λ", 0xF06D: "μ", 0xF073: "σ", 0xF057: "Ω", 0xF077: "ω", 0xF066: "φ", 0xF072: "ρ",
           0xF0A2: "′", 0xF0A0: " ", 0xF020: " ", 0xF0D7: "·", 0xF0CE: "∈", 0xF0C6: "∅"}
_PUA = re.compile("[\ue000-\uf8ff]")


def fix_symbols(text: str) -> str:
    text = text.translate(_SYMBOL)
    return _PUA.sub("", text)        # drop any private-use glyph we can't map


# Text that is part of every paper's furniture rather than a question.
_BACK_MATTER = re.compile(
    r"Permission to reproduce items where third-party|Every reasonable effort has been made by the publisher|"
    r"is part of Cambridge University Press|To avoid the issue of disclosure of answer-related|"
    r"^\s*Additional page\s*$|If you use the following lined page", re.I)
_INSTRUCTION = re.compile(
    r"^\s*(INSTRUCTIONS|INFORMATION|Additional materials?:?)\b|"
    r"\b(black or dark blue pen|HB pencil|erasable pen|correction fluid|bar ?codes?|"
    r"Write your name, centre number|Answer all questions|"
    r"Write your answers? (to each question )?in the space provided|"
    r"If additional space is needed|question number\(?s\)? must be clearly shown|"
    r"total mark for this paper is|number of marks for each question|"
    r"This document has \d+ pages|You should show all your working|"
    r"You must show all necessary working|Calculators? (must not|may) be used|"
    r"Blank pages are indicated|Electronic calculators|This document consists of)\b", re.I)


def clean_line(line: str) -> str:
    line = fix_symbols(line)
    for rx in _NOISE:
        line = rx.sub("", line)
    line = _DOTS.sub(" ", line)
    return re.sub(r"\s+", " ", line).strip()


def norm_qid(raw: str) -> str:
    return re.sub(r"\s+", "", raw).lower().replace("–", "-")


ROMAN = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x"]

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

_Q_START = re.compile(r"^(\d{1,2})\s+(?:\(([a-z])\)\s*)?(?:\(([ivx]+)\)\s*)?(.*)$")
_P_START = re.compile(r"^\(([a-z]|[ivx]+)\)\s*(?:\(([ivx]+)\)\s*)?(.*)$")


def parse_question_paper(path: Path) -> list[QPart]:
    lines: list[str] = []
    for page in pdf_pages(path):
        txt = page.extract_text() or ""
        lines.extend(clean_line(l) for l in txt.splitlines())
    lines = [l for l in lines if l]

    # skip the cover page instructions: start at first line that begins with "1 "
    # drop the copyright / acknowledgements page and any "additional page" at the end
    end = next((i for i, l in enumerate(lines) if _BACK_MATTER.search(l)), len(lines))
    lines = [l for l in lines[:end] if not _INSTRUCTION.search(l)]
    # skip the cover: start at the first "1 <text>" line that is not a duration like "1 hour 15 minutes"
    start = next((i for i, l in enumerate(lines)
                  if re.match(r"^1\s+\S", l) and not re.match(r"^1\s+hours?\b", l, re.I)), 0)
    lines = lines[start:]

    parts: dict[str, QPart] = {}
    order: list[str] = []
    q, letter, roman = 0, "", ""

    def cur_id() -> str:
        return f"{q}" + (f"({letter})" if letter else "") + (f"({roman})" if roman else "")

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
        if m and int(m.group(1)) == q + 1:
            q, letter, roman = int(m.group(1)), m.group(2) or "", m.group(3) or ""
            line = m.group(4)
        else:
            p = _P_START.match(line)
            if p:
                tok = p.group(1)
                is_letter = (len(tok) == 1 and tok not in "ivx") or (tok == "i" and letter == "h") \
                    or (tok in ("v", "x") and letter in ("u", "w"))
                if is_letter:
                    letter, roman = tok, p.group(2) or ""
                else:
                    roman = tok
                line = p.group(3)
        mk = _MARKS.search(line)
        if mk:
            line = _MARKS.sub("", line).strip()
        part = touch(line)
        if mk:
            part.marks = int(mk.group(1))

    # attach stems: text of ancestors gives context to each marked part
    for qid in order:
        anc = [a for a in order if qid != a and qid.startswith(a) and parts[a].marks is None]
        parts[qid].stem = " ".join(parts[a].text for a in anc if parts[a].text)
    return [parts[q] for q in order if parts[q].marks is not None]


# ---------------------------------------------------------------- mark scheme

_ROW_ID = re.compile(r"^(\d{1,2}(?:\s*\([a-z]\))?(?:\s*\([ivx]+\))?(?:\s*[-–]\s*\([ivx]+\))?)(?=\s|$)")


def _split_row(qid: str, answer: str, marks_cell: str) -> MSRow:
    row = MSRow(norm_qid(qid))
    for raw in answer.splitlines():
        l = clean_line(raw)
        if not l:
            continue
        codes_here = _CODE.findall(l)
        l_wo = _CODE.sub("", l).strip(" ;,")
        row.codes += [a + b for a, b in codes_here]
        if not l_wo:
            continue
        (row.guidance if _GUIDANCE.match(l_wo) else row.points).append(l_wo)
    mc = marks_cell or ""
    row.codes += [a + b for a, b in _CODE.findall(mc)]
    if row.codes:
        row.marks = sum(int(c[1]) for c in row.codes)
    else:
        nums = re.findall(r"\b(\d{1,2})\b", mc)
        if nums:
            row.marks = sum(int(n) for n in nums)
    return row


def _rows_from_tables(path: Path) -> list[MSRow]:
    rows: list[MSRow] = []
    for page in pdf_pages(path):
        for table in page.extract_tables() or []:
            for cells in table:
                cells = [c or "" for c in cells]
                if len(cells) < 3:
                    continue
                qid = cells[0].strip()
                if not _ROW_ID.match(qid.replace("\n", "")):
                    continue
                answer = cells[1]
                if len(cells) > 3:          # Question | Answer | Marks | Guidance
                    marks_cell, guidance = cells[2], cells[3]
                    answer = answer + ("\n" + "\n".join("note " + g for g in guidance.splitlines() if g.strip()) if guidance.strip() else "")
                else:
                    marks_cell = cells[2]
                rows.append(_split_row(qid.replace("\n", ""), answer, marks_cell))
    return rows


def _rows_from_text(path: Path) -> list[MSRow]:
    rows: list[MSRow] = []
    cur_id, buf, last_q = None, [], 0
    for page in pdf_pages(path):
        for raw in (page.extract_text() or "").splitlines():
            l = clean_line(raw)
            if not l:
                continue
            m = _ROW_ID.match(l)
            if m:
                qn = int(re.match(r"\d+", m.group(1)).group())
                if last_q <= qn <= last_q + 1 and ("(" in m.group(1) or len(l.split()) > 1):
                    if cur_id:
                        rows.append(_split_row(cur_id, "\n".join(buf), ""))
                    cur_id, buf, last_q = m.group(1), [l[m.end():].strip()], qn
                    continue
            if cur_id:
                if re.match(r"^total\b", l, re.I):
                    continue
                buf.append(l)
    if cur_id:
        rows.append(_split_row(cur_id, "\n".join(buf), ""))
    return rows


def parse_mark_scheme(path: Path) -> list[MSRow]:
    rows = _rows_from_tables(path)
    if len(rows) < 3:
        rows = _rows_from_text(path)
    merged: dict[str, MSRow] = {}
    for r in rows:                      # tables split across pages repeat the qid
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


def align(parts: list[QPart], rows: list[MSRow]) -> list[tuple[QPart, MSRow]]:
    by_id: dict[str, MSRow] = {}
    for r in rows:
        for q in _expand_range(r.qid):
            by_id.setdefault(q, r)
    out = []
    for p in parts:
        r = by_id.get(p.qid)
        if r is None:   # MS sometimes marks a whole part where the QP has sub-parts
            parent = re.sub(r"\([ivx]+\)$", "", p.qid)
            r = by_id.get(parent)
        if r is not None:
            out.append((p, r))
    return out
