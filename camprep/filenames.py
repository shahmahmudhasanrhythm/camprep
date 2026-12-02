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


def parse(path: Path) -> PaperId | None:
    m = _RX.match(path.stem)
    if not m:
        return None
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
