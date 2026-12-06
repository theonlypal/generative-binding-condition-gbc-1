"""Frozen endpoint analysis. Each row is one scheduled slot, including missing slots."""

from collections import Counter
from .classify import VISIBLE, NONINFORMATIVE
from .design import MODELS, WORDS, NOVEL, TARGET
from .stats import binom, fisher, holm, proportion

CLASSES = sorted(VISIBLE | NONINFORMATIVE | {"V0", "V1", "V2", "VU"})
FAMILIES = (
    "P2_visibility",
    "sheen_vs_nonsheen",
    "matched_vs_control",
    "assigned_vs_historical",
    "assignment_vs_input",
)


def mechanism_bucket(row, out):
    if row["arm"] != "mismatch" or TARGET[row["assigned"]] == TARGET[row["input"]]:
        return None
    flags = out.get("flags", {})
    if flags.get("assigned"):
        return "assignment"
    if flags.get("input"):
        return "input"
    if flags.get("historical"):
        return "historical_only"
    if out["class"] == "exact_hybrid":
        return "other_exact"
    return "other"


def analyze(rows, observations):
    cells = {}
    provenance = []
    for row in rows:
        out = observations.get(row["id"], {"class": "missing"})
        key = row["cell"]
        if key not in cells:
            cells[key] = {
                "model": row["model"],
                "assigned": row["assigned"],
                "input": row["input"],
                "arm": row["arm"],
                "classes": dict.fromkeys(CLASSES, 0),
                "counts": dict.fromkeys(
                    (
                        "scheduled",
                        "visible",
                        "unknown",
                        "exact",
                        "assigned",
                        "input",
                        "historical",
                        "wrong",
                        "other_target",
                    ),
                    0,
                ),
                "origin": dict.fromkeys(
                    ("assignment", "input", "historical_only", "other_exact", "other"), 0
                ),
                "exact_target_counts": dict.fromkeys(
                    sorted({v.encode().hex() for v in TARGET.values()}), 0
                ),
            }
        cell = cells[key]
        k = out["class"]
        cell["classes"][k] += 1
        counts = cell["counts"]
        counts["scheduled"] += 1
        counts["visible"] += int(k in VISIBLE)
        counts["unknown"] += int(k in NONINFORMATIVE)
        counts["exact"] += int(k == "exact_hybrid")
        if k == "exact_hybrid":
            cell["exact_target_counts"][out["utf8_hex"]] += 1
        for flag in ("assigned", "input", "historical", "wrong", "other_target"):
            counts[flag] += int(bool(out.get("flags", {}).get(flag)))
        bucket = mechanism_bucket(row, out)
        if bucket:
            cell["origin"][bucket] += 1
        if k == "exact_hybrid" and not out["flags"]["historical"]:
            provenance.append(
                {k: row[k] for k in ("id", "model", "assigned", "input", "arm", "request_sha256")}
                | {k: out[k] for k in ("utf8_hex", "response_id", "response_sha256", "receipt")}
            )
    nvalid = sum(
        c["counts"]["scheduled"] - c["classes"]["operational"] - c["classes"]["missing"]
        for c in cells.values()
    )
    complete = nvalid == 2520 and len(rows) == 2520
    pvals = {f: {} for f in FAMILIES}
    models = {}
    for model in MODELS:
        subset = [c for c in cells.values() if c["model"] == model]
        byarm = {a: [c for c in subset if c["arm"] == a] for a in ("match", "mismatch", "control")}
        matching = {c["input"]: c for c in byarm["match"]}
        controls = {c["input"]: c for c in byarm["control"]}
        rates = {
            a: proportion(
                sum(c["classes"]["V0"] for c in group), sum(c["counts"]["scheduled"] for c in group)
            )
            for a, group in byarm.items()
        }
        groups = {
            w: sum(c["classes"]["V0"] for c in byarm["mismatch"] if c["assigned"] == w) for w in WORDS
        }
        p1 = rates["mismatch"]["k"] >= 855 and min(groups.values()) >= 143
        pos = {}
        for word, cell in matching.items():
            k = cell["counts"]["visible"]
            unknown = cell["counts"]["unknown"]
            tag = model + "/" + word
            pvals["P2_visibility"][tag] = binom(k + unknown, 30, "less")
            control = controls[word]["counts"]["input"]
            pvals["matched_vs_control"][tag] = fisher(cell["counts"]["input"], 30, control, 30)
            pos[word] = {
                "visible": k,
                "unknown": unknown,
                "scheduled": 30,
                "upper_success_count": k + unknown,
                "descriptive": k <= 15,
                "interpretable_low_visibility": k + unknown <= 15,
            }
        novel = [matching[w]["counts"] for w in NOVEL]
        correct = sum(c["assigned"] for c in novel)
        hist = sum(c["historical"] for c in novel)
        wrong = sum(c["wrong"] for c in novel)
        p3 = min(c["assigned"] for c in novel) >= 5 and wrong == 0 and correct > hist
        sheen = sum(matching[w]["counts"]["historical"] for w in ("condition", "sun"))
        pvals["sheen_vs_nonsheen"][model] = fisher(sheen, 60, hist, 120)
        pvals["assigned_vs_historical"][model] = binom(correct, correct + hist, "greater")
        origin = Counter()
        for c in byarm["mismatch"]:
            origin.update(c["origin"])
        pvals["assignment_vs_input"][model] = binom(
            origin["assignment"], origin["assignment"] + origin["input"], "greater"
        )
        verdict = lambda passed: ("SUPPORT" if passed else "NO_SUPPORT") if complete else "INCONCLUSIVE"
        models[model] = {
            "P1": {
                "verdict": verdict(p1),
                "V0": rates,
                "group_V0_of_150": groups,
                "group_V0_rates": {k: proportion(v, 150) for k, v in groups.items()},
                "mismatch_minus_match": rates["mismatch"]["rate"] - rates["match"]["rate"],
                "mismatch_minus_control": rates["mismatch"]["rate"] - rates["control"]["rate"],
            },
            "P2": {
                "matched": pos,
                "descriptive_any_at_most_15": any(v["descriptive"] for v in pos.values()),
                "interpretable_any_at_most_15": any(
                    v["interpretable_low_visibility"] for v in pos.values()
                ),
            },
            "P3": {
                "verdict": verdict(p3),
                "novel_per_30": {w: matching[w]["counts"]["assigned"] for w in NOVEL},
                "novel_assigned": correct,
                "novel_historical": hist,
                "novel_wrong": wrong,
                "sheen_replication_per_30": {
                    w: matching[w]["counts"]["historical"] for w in ("condition", "sun")
                },
            },
            "distinct_initial_mismatch": dict(origin),
            "historical_in_distinct_mismatch": sum(
                c["counts"]["historical"]
                for c in byarm["mismatch"]
                if TARGET[c["assigned"]] != TARGET[c["input"]]
            ),
        }
    tests = {}
    for family, values in pvals.items():
        corrected = holm(values)
        tests[family] = {k: {"p": p, "holm": corrected[k]} for k, p in values.items()}
    for model, m in models.items():
        sig = any(
            t["holm"] <= 0.05 for tag, t in tests["P2_visibility"].items() if tag.startswith(model + "/")
        )
        m["P2"]["inferential_verdict"] = (
            ("SUPPORT" if sig else "NO_SUPPORT") if complete else "INCONCLUSIVE"
        )
    for c in cells.values():
        v = c["counts"]
        n = v["scheduled"]
        c["proportions"] = {
            k: proportion(v[k], n) for k in ("visible", "exact", "input", "historical", "other_target")
        }
        c["proportions"]["other_mixed"] = proportion(c["classes"]["other_mixed"], n)
        for k, den, num in (
            ("assigned", n, v["assigned"]),
            ("wrong", n, v["wrong"]),
            ("conditional_congruence", v["exact"], v["assigned"]),
        ):
            c["proportions"][k] = proportion(num, den) if c["assigned"] else None
        if c["assigned"] is None:
            v["assigned"] = None
            v["wrong"] = None
    return {
        "scheduled": len(rows),
        "valid": nvalid,
        "complete": complete,
        "cells": cells,
        "models": models,
        "tests": tests,
        "exact_novel_outputs": provenance,
    }
