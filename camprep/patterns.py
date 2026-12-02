"""Find what examiners reward: command-word behaviour, topic frequency, rewarded phrases,
recurring question types."""
from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from sklearn.cluster import KMeans
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, CountVectorizer, TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

# Cambridge command words (from the syllabus documents), longest phrases first
COMMAND_WORDS = [
    "what is meant by", "show that", "state and explain", "analyse", "assess", "calculate",
    "comment", "compare", "complete", "consider", "contrast", "deduce", "define", "demonstrate",
    "describe", "determine", "develop", "discuss", "draw", "estimate", "evaluate", "examine",
    "explain", "give", "identify", "justify", "label", "list", "measure", "name", "outline",
    "plot", "predict", "show", "sketch", "state", "suggest", "summarise", "use", "write",
]
# Words maths papers use that are not on the official command-word list
COMMAND_WORDS += ["find", "solve", "express", "hence", "differentiate", "integrate", "expand",
                  "factorise", "simplify", "prove", "verify", "work out", "obtain", "convert", "rearrange"]
COMMAND_WORDS.sort(key=len, reverse=True)
_CW_ALIASES = {"what is meant by": "define", "state and explain": "explain", "show": "show that"}
_MCQ = re.compile(r"(?:^|\s)A\s.+\sB\s.+\sC\s.+\sD\s", re.S)
_CW_RX = re.compile(r"(?:^|[.?!:]\s+|\b(?:and|then|hence)\s+)(" + "|".join(COMMAND_WORDS) + r")\b", re.I)


def command_word(text: str, points: list[str] | None = None) -> str:
    if points and len(points) == 1 and points[0].startswith("Answer ") and _MCQ.search(text or ""):
        return "multiple choice"
    m = _CW_RX.search(text or "")
    if not m:
        m = re.search(r"\b(" + "|".join(COMMAND_WORDS) + r")\b", text or "", re.I)
    if not m:
        return "other"
    cw = m.group(1).lower()
    return _CW_ALIASES.get(cw, cw)


_GENERIC = set(ENGLISH_STOP_WORDS) | set(" ".join(COMMAND_WORDS).split()) | {
    "answer", "answers", "fig", "figure", "shown", "value", "values", "mark", "marks", "allow", "accept",
    "reject", "ignore", "ecf", "owtte", "unit", "units", "required", "using", "number", "reason", "reasons",
    "question", "table", "diagram", "graph", "does", "difference", "meant", "correct", "following"}
# words every mark scheme uses whatever the topic ("Obtain correct answer", "State or imply ...")
_MS_FILLER = {"answer", "answers", "obtain", "obtained", "correct", "correctly", "imply", "implied", "carry",
              "attempt", "method", "equivalent", "oe", "soi", "awrt", "cao", "ft", "isw", "allow", "accept",
              "ignore", "reject", "condone", "unsimplified", "simplified", "value", "values", "expression",
              "form", "terms", "term", "sufficient", "complete", "completely", "valid", "using", "state",
              "substitute", "seen", "least", "exact", "final", "working", "dp", "sf", "use", "given", "ex", "eg"}
_GENERIC |= _MS_FILLER


def _doc(item: dict) -> str:
    return f"{item['stem']} {item['question']}"


def _points(item: dict) -> str:
    return " ".join(item["ms_points"])


# ---------------------------------------------------------------- topics

def assign_topics(items: list[dict], topics_file: Path | None = None, k: int | None = None) -> dict[str, list[str]]:
    """Set item['topic']. With a topics file ({"Topic": ["keyword", ...]}) use keyword scoring,
    otherwise cluster the questions. Returns {topic: [defining terms]}."""
    if not items:
        return {}
    if topics_file:
        topics = json.loads(Path(topics_file).read_text(encoding="utf-8-sig"))
        for it in items:
            text = (_doc(it) + " " + _points(it)).lower()
            scores = {t: sum(len(re.findall(r"\b" + re.escape(w.lower()) + r"\b", text)) for w in kws)
                      for t, kws in topics.items()}
            best = max(scores, key=scores.get)
            it["topic"] = best if scores[best] > 0 else "Unclassified"
        return topics

    # Cambridge questions usually stay on one topic, so cluster whole questions, not parts.
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for it in items:
        groups[(it["paper_key"], it["qid"].split("(")[0])].append(it)
    keys = list(groups)
    docs = [" ".join(_doc(it) + " " + _points(it) for it in groups[g]) for g in keys]
    vec = TfidfVectorizer(stop_words=list(_GENERIC), ngram_range=(1, 2), min_df=1, max_df=0.5,
                          token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z-]{2,}\b", sublinear_tf=True)
    X = vec.fit_transform(docs)
    k = k or max(2, min(30, round(math.sqrt(len(keys) / 2)) or 2))
    k = min(k, len(keys))
    km = KMeans(n_clusters=k, n_init=10, random_state=0).fit(X)
    terms = np.array(vec.get_feature_names_out())
    names: dict[int, list[str]] = {}
    for c in range(k):
        top: list[str] = []
        for t in terms[np.argsort(km.cluster_centers_[c])[::-1]]:
            if not any(w in t.split() or t in w.split() for w in top):
                top.append(t)
            if len(top) == 4:
                break
        names[c] = top
    for g, c in zip(keys, km.labels_):
        for it in groups[g]:
            it["topic"] = " / ".join(names[c][:3])
    return {" / ".join(v[:3]): v for v in names.values()}


# ---------------------------------------------------------------- rewarded phrases

def rewarded_phrases(items: list[dict], groups: dict[str, list[int]], top: int = 15) -> dict[str, list[dict]]:
    """Phrases that appear in many marking points of a group and more than elsewhere."""
    docs = [_points(it).lower() for it in items]
    if not any(docs):
        return {}
    cv = CountVectorizer(stop_words=list(ENGLISH_STOP_WORDS | _MS_FILLER), ngram_range=(1, 3), binary=True, min_df=2,
                         token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z-]+\b")
    try:
        X = cv.fit_transform(docs)
    except ValueError:
        return {}
    terms = cv.get_feature_names_out()
    glob = np.asarray(X.mean(axis=0)).ravel() + 1e-9
    out = {}
    for g, idx in groups.items():
        if len(idx) < 2:
            continue
        sub = X[idx]
        counts = np.asarray(sub.sum(axis=0)).ravel()
        support = counts / len(idx)
        score = support * np.log1p(support / glob)
        length = np.array([len(t.split()) for t in terms])
        order = np.lexsort((-length, -np.round(score, 6)))   # best score first, longer phrase on ties
        picked: list[dict] = []
        for j in order:
            if counts[j] < 2 or len(picked) >= top:
                continue
            t = terms[j]
            tw = set(t.split())
            # skip phrases that mostly overlap one already picked (sliding trigrams of one sentence)
            if any(tw & set(p["phrase"].split()) for p in picked):
                continue
            picked.append({"phrase": t, "in_items": int(counts[j]), "of": len(idx)})
        out[g] = picked
    return out


# ---------------------------------------------------------------- recurring question types

def recurring(items: list[dict], threshold: float = 0.55) -> list[list[int]]:
    docs = [it["question"] for it in items]
    if len(docs) < 2:
        return []
    X = TfidfVectorizer(stop_words="english").fit_transform(docs)
    S = cosine_similarity(X)
    seen, groups = set(), []
    for i in range(len(items)):
        if i in seen:
            continue
        g = [j for j in range(len(items)) if S[i, j] >= threshold
             and items[j]["paper_key"] != items[i]["paper_key"]] + [i]
        g = sorted(set(g))
        if len({items[j]["paper_key"] for j in g}) >= 2:
            seen.update(g)
            groups.append(g)
    return sorted(groups, key=len, reverse=True)


# ---------------------------------------------------------------- full analysis

def analyse(items: list[dict], topics_file: Path | None = None, k: int | None = None) -> dict:
    for it in items:
        it["command_word"] = command_word(it["question"], it["ms_points"])
    topic_terms = assign_topics(items, topics_file, k)
    sessions = sorted({(it["year"], it["session"]) for it in items})
    n_sessions = max(1, len(sessions))

    # command words
    by_cw: dict[str, list[int]] = defaultdict(list)
    for i, it in enumerate(items):
        by_cw[it["command_word"]].append(i)
    cw_stats = {}
    for cw, idx in sorted(by_cw.items(), key=lambda kv: -len(kv[1])):
        marks = [items[i]["marks"] or 0 for i in idx]
        pts = [len(items[i]["ms_points"]) for i in idx]
        code_seq = Counter(" ".join(items[i]["ms_codes"]) for i in idx if items[i]["ms_codes"])
        codes = Counter(c[0] for i in idx for c in items[i]["ms_codes"])
        total_codes = sum(codes.values()) or 1
        cw_stats[cw] = {
            "count": len(idx),
            "avg_marks": round(float(np.mean(marks)), 2),
            "points_listed_per_mark": round(float(np.sum(pts) / max(1, np.sum(marks))), 2),
            "share_method_marks": round((codes["M"] + codes["C"]) / total_codes, 2),
            "share_independent_marks": round(codes["B"] / total_codes, 2),
            "common_mark_patterns": code_seq.most_common(3),
            "with_reject_or_ignore": sum(1 for i in idx if any(re.match(r"(reject|ignore|do not)", g, re.I)
                                                                for g in items[i]["ms_guidance"])),
        }

    # topics
    by_topic: dict[str, list[int]] = defaultdict(list)
    for i, it in enumerate(items):
        by_topic[it["topic"]].append(i)
    phrases_t = rewarded_phrases(items, by_topic)
    phrases_cw = rewarded_phrases(items, by_cw, top=10)
    topic_stats = {}
    for t, idx in sorted(by_topic.items(), key=lambda kv: -sum(items[i]["marks"] or 0 for i in kv[1])):
        seen_in = {(items[i]["year"], items[i]["session"]) for i in idx}
        topic_stats[t] = {
            "parts": len(idx),
            "total_marks": int(sum(items[i]["marks"] or 0 for i in idx)),
            "appears_in_sessions": f"{len(seen_in)}/{n_sessions}",
            "frequency": round(len(seen_in) / n_sessions, 2),
            "last_seen": max(seen_in)[0],
            "command_words": Counter(items[i]["command_word"] for i in idx).most_common(5),
            "rewarded_phrases": phrases_t.get(t, []),
            "item_ids": [items[i]["id"] for i in idx],
        }

    rec = recurring(items)
    return {
        "n_items": len(items),
        "sessions": [f"{s}{y}" for y, s in sessions],
        "topic_terms": topic_terms,
        "command_words": cw_stats,
        "command_word_phrases": phrases_cw,
        "topics": topic_stats,
        "recurring_types": [
            {"papers": sorted({items[j]["paper_key"] for j in g}),
             "qids": [f"{items[j]['paper_key']} {items[j]['qid']}" for j in g],
             "topic": items[g[0]]["topic"],
             "item_ids": [items[j]["id"] for j in g]}
            for g in rec[:40]
        ],
    }


def write_report(a: dict, path: Path) -> None:
    L = ["# Marking-pattern report", "",
         f"{a['n_items']} question parts with mark schemes, sessions: {', '.join(a['sessions'])}", "",
         "## How each command word is marked", "",
         "| Command word | Parts | Avg marks | Points listed per mark | Method marks | Common mark pattern |",
         "|---|---|---|---|---|---|"]
    for cw, s in a["command_words"].items():
        pat = ", ".join(f"`{p}`" for p, _ in s["common_mark_patterns"][:2]) or "-"
        L.append(f"| {cw} | {s['count']} | {s['avg_marks']} | {s['points_listed_per_mark']} | "
                 f"{int(s['share_method_marks']*100)}% | {pat} |")
    L += ["", "Points listed per mark above 1 means the scheme lists more creditworthy points than marks: "
          "any of several answers score, so write the clearest ones. Method marks (M/C) mean working earns "
          "credit even when the final answer is wrong.", "", "## Topics by marks available", ""]
    for t, s in a["topics"].items():
        L.append(f"### {t}")
        L.append(f"- {s['parts']} parts, {s['total_marks']} marks, in {s['appears_in_sessions']} sessions "
                 f"(last {s['last_seen']})")
        L.append("- Command words: " + ", ".join(f"{c} ({n})" for c, n in s["command_words"]))
        if s["rewarded_phrases"]:
            L.append("- Phrases the mark scheme keeps rewarding: " + "; ".join(
                f"**{p['phrase']}** ({p['in_items']}/{p['of']})" for p in s["rewarded_phrases"][:10]))
        L.append("")
    if a["recurring_types"]:
        L += ["## Question types that come back", ""]
        for r in a["recurring_types"][:20]:
            L.append(f"- {r['topic']}: " + ", ".join(r["qids"]))
    path.write_text("\n".join(L) + "\n", encoding="utf-8")
