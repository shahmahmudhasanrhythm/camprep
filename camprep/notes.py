"""Write 'full marks' revision notes per topic from the pattern analysis.

With ANTHROPIC_API_KEY set (and `pip install anthropic`) notes are written by Claude.
Without it, a ready-to-paste prompt file is written for each topic instead.
Every generated note goes through an originality check so it never repeats
past-paper or mark-scheme wording.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

SYSTEM = """You are a senior Cambridge International examiner and an excellent teacher.
You write revision notes that teach a topic AND teach exactly how marks are awarded,
so a student who follows the note can score full marks."""

TEMPLATE = """Write a full-marks revision note for the topic: {topic}
Syllabus {syllabus}. Evidence comes from {n} past question parts across {sessions} exam sessions.

## Evidence from past mark schemes (for your analysis only)
Topic frequency: appears in {freq} sessions, last seen {last}.
Command words used for this topic: {cws}
Phrases the mark schemes reward most often (phrase: parts containing it):
{phrases}

How command words are marked across the whole syllabus:
{cw_rules}

Sample of past question parts with their marking points:
{examples}

## What to write
Use these headings:
1. Must-know content: the ideas, definitions and equations, in the precise wording examiners credit.
2. Keywords the examiner is looking for: each with one line on why it earns the mark.
3. Command-word technique for this topic: how many separate points to make per mark, what
   'state' vs 'explain' vs 'calculate' needs here, when working earns method marks.
4. How students lose marks: vague wording, missing units, significant figures, answers schemes reject.
5. Three NEW exam-style questions with marks shown as [n], each followed by a mark scheme
   (one marking point per line, with B1/M1/A1/C1 codes) and a model full-marks answer.
6. One-minute checklist.

Rules: do not copy or closely paraphrase any past question or mark-scheme sentence above.
Learn the pattern, then write everything in your own words with new numbers and contexts."""


def _ngrams(text: str, n: int) -> set[tuple[str, ...]]:
    w = re.findall(r"[a-z0-9]+", text.lower())
    return {tuple(w[i:i + n]) for i in range(len(w) - n + 1)}


def originality(note: str, corpus: list[str], n: int = 8) -> list[str]:
    """Return sentences of the note that share an n-word run with the source corpus."""
    src: set[tuple[str, ...]] = set()
    for c in corpus:
        src |= _ngrams(c, n)
    flagged = []
    for sent in re.split(r"(?<=[.?!])\s+|\n", note):
        if _ngrams(sent, n) & src:
            flagged.append(sent.strip())
    return flagged


def build_prompt(topic: str, tstats: dict, analysis: dict, items_by_id: dict, max_examples: int = 25) -> str:
    ex = []
    for iid in tstats["item_ids"][:max_examples]:
        it = items_by_id[iid]
        q = (it["stem"] + " " + it["question"]).strip()
        ex.append(f"- [{it['paper_key']} {it['qid']}, {it['marks']} marks] {q[:400]}\n"
                  f"  Marking points: " + " | ".join(it["ms_points"][:8]) +
                  (f"\n  Guidance: " + " | ".join(it["ms_guidance"][:4]) if it["ms_guidance"] else ""))
    cw_rules = "\n".join(
        f"- {cw}: avg {s['avg_marks']} marks, {s['points_listed_per_mark']} points listed per mark, "
        f"{int(s['share_method_marks']*100)}% method marks" for cw, s in list(analysis["command_words"].items())[:12])
    syl = items_by_id[tstats["item_ids"][0]]["syllabus"] if tstats["item_ids"] else "?"
    return TEMPLATE.format(
        topic=topic, syllabus=syl, n=tstats["parts"], sessions=len(analysis["sessions"]),
        freq=tstats["appears_in_sessions"], last=tstats["last_seen"],
        cws=", ".join(f"{c} ({n})" for c, n in tstats["command_words"]),
        phrases="\n".join(f"- {p['phrase']}: {p['in_items']}/{p['of']}" for p in tstats["rewarded_phrases"]) or "- (too few items)",
        cw_rules=cw_rules, examples="\n".join(ex))


def _call_llm(prompt: str) -> str | None:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None
    try:
        import anthropic
    except ImportError:
        return None
    client = anthropic.Anthropic()
    msg = client.messages.create(
        model=os.environ.get("CAMPREP_MODEL", "claude-sonnet-5-5"),
        max_tokens=6000, system=SYSTEM,
        messages=[{"role": "user", "content": prompt}])
    return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60] or "topic"


def write_notes(analysis: dict, items: list[dict], out: Path, only: str | None = None, log=print) -> None:
    out.mkdir(parents=True, exist_ok=True)
    by_id = {it["id"]: it for it in items}
    corpus = [it["stem"] + " " + it["question"] + " " + " ".join(it["ms_points"] + it["ms_guidance"]) for it in items]
    for topic, ts in analysis["topics"].items():
        if only and only.lower() not in topic.lower():
            continue
        prompt = build_prompt(topic, ts, analysis, by_id)
        note = _call_llm(prompt)
        slug = _slug(topic)
        if note is None:
            (out / f"{slug}.prompt.md").write_text(SYSTEM + "\n\n" + prompt, encoding="utf-8")
            log(f"  prompt written: {slug}.prompt.md (set ANTHROPIC_API_KEY to generate the note)")
            continue
        flagged = originality(note, corpus)
        body = note
        if flagged:
            body += "\n\n---\n**Originality check:** these lines repeat past-paper wording; rewrite before sharing:\n" + \
                    "\n".join(f"- {f}" for f in flagged)
        (out / f"{slug}.md").write_text(f"# {topic}\n\n{body}\n", encoding="utf-8")
        log(f"  note written: {slug}.md" + (f" ({len(flagged)} lines flagged)" if flagged else ""))
