"""Parse Cambridge International file names, e.g. 9702_s23_qp_22.pdf.

Pattern: <syllabus>_<session><yy>_<type>_<paper><variant>.pdf
  session: s = May/June, w = Oct/Nov, m = Feb/March, y = specimen
  type:    qp = question paper, ms = mark scheme, er = examiner report,
           gt = grade thresholds, in = insert, ci = confidential instructions
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

SESSIONS = {"s": "May/June", "w": "Oct/Nov", "m": "Feb/March", "y": "Specimen"}

_RX = re.compile(
    r"^(?P<syl>\d{4})_(?P<ses>[swmy])(?P<yy>\d{2})_(?P<kind>qp|ms|er|gt|in|ci|sf|pm)"
    r"(?:_(?P<paper>\d)(?P<variant>\d)?)?$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PaperId:
    syllabus: str
    session: str      # s / w / m / y
    year: int
    kind: str         # qp / ms / er ...
    paper: str        # "2"
    variant: str      # "2" or ""
    path: Path

    @property
    def key(self) -> str:
        """Key shared by a question paper and its mark scheme."""
        return f"{self.syllabus}_{self.session}{self.year % 100:02d}_{self.paper}{self.variant}"

    @property
    def label(self) -> str:
        return f"{self.syllabus} {SESSIONS.get(self.session, self.session)} {self.year} P{self.paper}{self.variant}"


# Names used on cambridgeinternational.org past-paper pages, e.g.
#   567744-june-2024-question-paper-11.pdf, 567738-june-2024-mark-scheme-paper-11.pdf,
#   751747-2020-specimen-paper-1.pdf, 766442-2027-specimen-paper-1-mark-scheme.pdf
# The syllabus code is taken from the nearest parent folder named like 9709 (or "...-9709").
_WEB_SES = {"june": "s", "may": "s", "november": "w", "october": "w", "march": "m", "february": "m"}
_WEB_RX = re.compile(
    r"^\d+-(?P<mon>june|may|november|october|march|february)-(?P<year>\d{4})-"
    r"(?P<kind>question-paper|mark-scheme)(?:-paper)?-(?P<paper>\d)(?P<variant>\d)?$", re.I)
_WEB_SPEC = re.compile(
    r"^\d+-(?P<year>\d{4})-specimen-(?:(?P<ms1>mark-scheme)-)?paper-(?P<paper>\d)(?P<variant>\d)?"
    r"(?:-(?P<ms2>mark-scheme))?$", re.I)


def _syllabus_from_folders(path: Path) -> str | None:
    for parent in path.parents:
        m = re.search(r"(?:^|\D)(\d{4})$", parent.name)
        if m:
            return m.group(1)
    return None


def _parse_web(path: Path) -> PaperId | None:
    syl = _syllabus_from_folders(path)
    if not syl:
        return None
    m = _WEB_RX.match(path.stem)
    if m:
        return PaperId(syl, _WEB_SES[m["mon"].lower()], int(m["year"]),
                       "qp" if m["kind"].lower().startswith("question") else "ms",
                       m["paper"], m["variant"] or "", path)
    m = _WEB_SPEC.match(path.stem)
    if m:
        return PaperId(syl, "y", int(m["year"]), "ms" if (m["ms1"] or m["ms2"]) else "qp",
                       m["paper"], m["variant"] or "", path)
    return None


def parse(path: Path) -> PaperId | None:
    m = _RX.match(path.stem)
    if not m:
        return _parse_web(path)
    return PaperId(
        syllabus=m["syl"],
        session=m["ses"].lower(),
        year=2000 + int(m["yy"]),
        kind=m["kind"].lower(),
        paper=m["paper"] or "",
        variant=m["variant"] or "",
        path=path,
    )


def pair_papers(folder: Path) -> tuple[list[tuple[PaperId, PaperId]], list[Path]]:
    """Return (qp, ms) pairs found under folder, plus files that could not be paired."""
    qps: dict[str, PaperId] = {}
    mss: dict[str, PaperId] = {}
    skipped: list[Path] = []
    for p in sorted(folder.rglob("*.pdf")):
        pid = parse(p)
        if pid is None:
            skipped.append(p)
        elif pid.kind == "qp":
            qps[pid.key] = pid
        elif pid.kind == "ms":
            mss[pid.key] = pid
    pairs = [(qps[k], mss[k]) for k in sorted(qps) if k in mss]
    unpaired = [qps[k].path for k in qps if k not in mss] + [mss[k].path for k in mss if k not in qps]
    return pairs, skipped + unpaired
