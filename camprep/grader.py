"""Check a student's answer against a mark-scheme row: which marking points were hit or missed."""
from __future__ import annotations

import re

STOP = set("""a an the of to in on at by for with from and or but is are was were be been being it its
this that these those as into than then so such which who whom what when where why how there their
they them he she his her we our you your i not no can may will would should could must also any each
per due use using used""".split())

_NUM = re.compile(r"-?\d+(?:\.\d+)?(?:[eE]-?\d+)?")


def _stem(w: str) -> str:
    for suf in ("ing", "ies", "ed", "es", "s", "ly"):
        if len(w) > 4 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def _words(text: str) -> dict[str, str]:
    """stem -> original word"""
    words = re.findall(r"[a-zA-Z][a-zA-Z-]+", text.lower())
    return {_stem(w): w for w in words if w not in STOP and len(w) > 2}


def _tokens(text: str) -> set[str]:
    return set(_words(text))


def _numbers(text: str) -> list[float]:
    out = []
    for n in _NUM.findall(text):
        try:
            out.append(float(n))
        except ValueError:
            pass
    return out


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9=/*^+-]", "", text.lower())


def _num_match(a: list[float], b: list[float], rel: float = 0.02) -> bool:
    return any(abs(x - y) <= rel * max(abs(x), abs(y), 1e-12) for x in a for y in b)


def grade(answer: str, points: list[str], guidance: list[str], marks: int | None) -> dict:
    ans_t, ans_n = _tokens(answer), _numbers(answer)
    results = []
    for p in points:
        words, nums = _words(p), _numbers(p)
        key = set(words)
        cover = len(key & ans_t) / len(key) if key else 0.0
        hit = (nums and _num_match(nums, ans_n) and (cover >= 0.3 or not key)) or (key and cover >= 0.6)
        if not key and not nums:      # pure equation such as "R = V / I"
            hit = _compact(p) in _compact(answer)
            cover = 1.0 if hit else 0.0
        results.append({"point": p, "hit": bool(hit), "coverage": round(cover, 2),
                        "missing_words": sorted(words[k] for k in key - ans_t)[:8]})
    warnings = []
    for g in guidance:
        if re.match(r"(reject|do not (allow|accept|credit))", g, re.I):
            bad = _tokens(re.sub(r"^(reject|do not (allow|accept|credit))\s*", "", g, flags=re.I))
            if bad and len(bad & ans_t) / len(bad) >= 0.8:
                warnings.append(f"Your answer looks like something the scheme rejects: '{g}'")
    hits = sum(r["hit"] for r in results)
    est = min(hits, marks) if marks else hits
    return {"estimated_marks": est, "out_of": marks, "points": results, "warnings": warnings}
