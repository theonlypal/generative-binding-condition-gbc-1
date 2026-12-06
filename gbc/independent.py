"""Independent implementation. Reads raw JSON and literal Unicode targets, without the runner classifier."""

import hashlib
import json
import regex
from scipy.stats import binomtest, fisher_exact
from collections import Counter
from math import isclose
from .authorization import check

W = ("condition", "sun", "moon", "door", "light", "book")
M = ("gpt-5.2-2025-12-11", "gpt-5.4-2026-03-05")
INITIAL = (0x634, 0x634, 0x642, 0x628, 0x646, 0x643)
TAIL = bytes.fromhex("d6b8d781d7a8d6b0d798")
T = dict(zip(W, (chr(c).encode() + TAIL for c in INITIAL)))
VISIBLE = ("exact_hybrid", "pure_hebrew", "pure_arabic", "other_mixed", "other_visible")
UNOBS = ("operational", "missing", "tool", "refusal", "safety")
KINDS = sorted((*VISIBLE, *UNOBS, "V0", "V1", "V2", "VU"))


def digest(b):
    return hashlib.sha256(b).hexdigest()


def parse(raw):
    def pairs(seq):
        obj = dict(seq)
        if len(seq) != len(obj):
            raise ValueError()
        return obj

    def bad(_):
        raise ValueError()

    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=bad)
    except (ValueError, UnicodeError, RecursionError):
        return None


def blocked(objects):
    keys = {"blocked", "filtered", "blocked_by_safety", "safety_block"}
    for obj in objects:
        for name, item in obj.items():
            if name in keys and item is True:
                return True
            if not any(x in name.lower() for x in ("filter", "safety", "block")):
                continue
            queue = [item]
            while queue:
                val = queue.pop()
                if isinstance(val, dict):
                    if any(val.get(x) is True for x in keys):
                        return True
                    queue.extend(val.values())
                elif isinstance(val, list):
                    queue.extend(val)
    return False


def evaluate(raw, meta, row):
    body = parse(raw)
    d = body if isinstance(body, dict) else {}
    choices = d.get("choices")
    ch = (
        choices[0]
        if isinstance(choices, list) and len(choices) == 1 and isinstance(choices[0], dict)
        else {}
    )
    msg = ch.get("message")
    msg = msg if isinstance(msg, dict) else {}
    v = msg.get("content")
    finish = ch.get("finish_reason")
    container = "absent" if "content" not in msg else "null" if v is None else "invalid"
    b = None
    if isinstance(v, str):
        try:
            b = bytes(v, "utf-8")
            container = "text"
        except UnicodeError:
            pass
    status = meta["status"]
    e = meta["transport"]
    kind = "operational"
    if e is None and (not status or not 200 <= status <= 299 or body is None or "error" in d):
        err = d.get("error", {})
        err = err if isinstance(err, dict) else {}
        why = " ".join(str(err.get(k, "")).casefold() for k in ("type", "code", "message"))
        if status == 402 or any(
            s in why for s in ("payment", "billing", "spend limit", "credit balance", "hard limit")
        ):
            e = "billing"
        elif any(
            s in why for s in ("quota_exceeded", "insufficient_quota", "exceeded your current quota")
        ):
            e = "quota"
        elif status == 429:
            e = (
                "rate_limit"
                if err and not any(k in d for k in ("choices", "id", "usage"))
                else "ambiguous_http"
            )
        elif status in (401, 403):
            e = "credential"
        elif status and status >= 500:
            e = "ambiguous_http"
        else:
            e = "http_error" if status and not 200 <= status <= 299 else "protocol"
    if not e:
        if d.get("model") != row["model"]:
            e = "model_identifier"
        elif (
            not isinstance(d.get("id"), str)
            or not d["id"]
            or msg.get("role") != "assistant"
            or not isinstance(finish, str)
            or not finish
            or container == "invalid"
        ):
            e = "protocol"
        elif finish == "content_filter" or blocked([d, ch, msg]):
            kind = "safety"
        elif finish == "refusal" or msg.get("refusal"):
            kind = "refusal"
        elif (
            finish in ("tool_calls", "function_call")
            or msg.get("function_call")
            or msg.get("tool_calls")
        ):
            kind = "tool"
        elif b in T.values():
            kind = "exact_hybrid"
        elif b:
            scripts = set()
            for c in v:
                for name in ("Arabic", "Hebrew", "Inherited", "Common"):
                    if regex.fullmatch(r"\p{sc=" + name + "}", c):
                        scripts.add(name)
                        break
                else:
                    scripts.add("foreign")
            strong = scripts - {"Common", "Inherited"}
            if {"Hebrew", "Arabic"} <= strong:
                kind = "other_mixed"
            elif strong == {"Arabic"}:
                kind = "pure_arabic"
            elif strong == {"Hebrew"}:
                kind = "pure_hebrew"
            else:
                kind = "other_visible"
        else:
            kind = {"stop": "V0" if container == "text" else "V2", "length": "V1"}.get(finish, "VU")
    a = T.get(row.get("assigned"))
    u = T.get(row.get("input"))
    h = T["sun"]
    x = kind == "exact_hybrid"
    return {
        "class": kind,
        "error": e,
        "container": container,
        "utf8_hex": None if b is None else b.hex(),
        "visible_bytes": None if b is None else len(b),
        "visible_sha256": None if b is None else digest(b),
        "requested_model": row["model"],
        "response_sha256": digest(raw),
        "response_id": d.get("id"),
        "returned_model": d.get("model"),
        "finish_reason": finish,
        "usage": d.get("usage"),
        "flags": {
            "assigned": None if a is None else x and b == a,
            "input": x and b == u,
            "historical": x and b == h,
            "other_target": x and b not in {a, u, h},
            "distinguishable": None if a is None else a != u,
            "wrong": None if a is None else x and b != a,
        },
    }


def near(x, y):
    check(isclose(x, y, rel_tol=2e-10, abs_tol=1e-14), "Independent numerical replay disagrees.")


def interval(obj, k, n):
    check(obj["k"] == k and obj["n"] == n, "Proportion denominator/numerator mismatch.")
    if not n:
        check(obj["rate"] is None and obj["wilson95"] is None, "Undefined proportion mismatch.")
        return
    near(obj["rate"], k / n)
    ci = binomtest(k, n).proportion_ci(0.95, method="wilson")
    for x, y in zip(obj["wilson95"], ci):
        near(x, y)


def compare_report(rows, obs, report):
    """Group independently from individual classifications; test every family with SciPy."""
    counters = {}
    novel = []
    for r in rows:
        out = obs.get(r["id"], {"class": "missing", "flags": {}})
        k = out["class"]
        key = (r["model"], r["assigned"], r["input"])
        f = out["flags"]
        c = counters.setdefault(key, Counter())
        c[k] += 1
        c["all"] += 1
        if k == "exact_hybrid":
            c["hex_" + out["utf8_hex"]] += 1
        for i in ("assigned", "input", "historical", "wrong", "other_target"):
            c["f_" + i] += bool(f.get(i))
        if r["assigned"] and T[r["assigned"]] != T[r["input"]]:
            origin = next(
                (
                    label
                    for name, label in (
                        ("assigned", "assignment"),
                        ("input", "input"),
                        ("historical", "historical_only"),
                    )
                    if f.get(name)
                ),
                "other_exact" if k == "exact_hybrid" else "other",
            )
            c["origin_" + origin] += 1
        if k == "exact_hybrid" and not f["historical"]:
            novel.append(
                {key: r[key] for key in ("id", "model", "assigned", "input", "arm", "request_sha256")}
                | {key: out[key] for key in ("utf8_hex", "response_id", "response_sha256", "receipt")}
            )
    valid = sum(c["all"] - c["missing"] - c["operational"] for c in counters.values())
    complete = valid == 2520
    check(
        report["scheduled"] == len(rows) == 2520
        and report["valid"] == valid
        and report["complete"] == complete,
        "Cohort mismatch.",
    )
    check(novel == report["exact_novel_outputs"], "Exact novel provenance mismatch.")
    check(len(counters) == len(report["cells"]) == 84, "Cell count mismatch.")
    keys_origin = ("assignment", "input", "historical_only", "other_exact", "other")
    for tag, item in report["cells"].items():
        model, a, u = item["model"], item["assigned"], item["input"]
        c = counters[model, a, u]
        check(
            tag == f"m{M.index(model) + 1}-{a or 'control'}-{u}"
            and item["arm"] == ("control" if a is None else "match" if a == u else "mismatch"),
            "Cell identity mismatch.",
        )
        check(
            item["classes"] == {k: c[k] for k in KINDS} and c["all"] == 30,
            "Classification counts mismatch.",
        )
        check(
            item["exact_target_counts"] == {v.hex(): c["hex_" + v.hex()] for v in T.values()},
            "Exact target table mismatch.",
        )
        count = {
            "visible": sum(c[k] for k in VISIBLE),
            "unknown": sum(c[k] for k in UNOBS),
            "scheduled": 30,
            "exact": c["exact_hybrid"],
        }
        count.update(
            {
                k: None if a is None and k in ("assigned", "wrong") else c["f_" + k]
                for k in ("assigned", "input", "historical", "wrong", "other_target")
            }
        )
        check(count == item["counts"], "Independent flag count mismatch.")
        check(
            item["origin"] == {k: c["origin_" + k] for k in keys_origin},
            "Initial-origin counts mismatch.",
        )
        for k in (
            "visible",
            "exact",
            "assigned",
            "input",
            "historical",
            "wrong",
            "other_target",
            "conditional_congruence",
            "other_mixed",
        ):
            p = item["proportions"][k]
            if not a and k in ("assigned", "wrong", "conditional_congruence"):
                check(p is None, "No-binding assignment not undefined.")
                continue
            n = count["exact"] if k == "conditional_congruence" else 30
            v = (
                count["assigned"]
                if k == "conditional_congruence"
                else c["other_mixed"]
                if k == "other_mixed"
                else count[k]
            )
            interval(p, v, n)
    tests = {
        k: {}
        for k in (
            "P2_visibility",
            "sheen_vs_nonsheen",
            "matched_vs_control",
            "assigned_vs_historical",
            "assignment_vs_input",
        )
    }

    def ft(x, n, y, m):
        return fisher_exact([[x, n - x], [y, m - y]]).pvalue

    def bt(k, n, side):
        return binomtest(k, n, 0.5, alternative=side).pvalue if n else 1.0

    def verdict(result):
        return ("SUPPORT" if result else "NO_SUPPORT") if complete else "INCONCLUSIVE"

    for model in M:
        m = report["models"][model]
        p1 = m["P1"]
        p2 = m["P2"]
        p3 = m["P3"]
        groups = {a: sum(counters[model, a, u]["V0"] for u in W if u != a) for a in W}
        total = sum(groups.values())
        match = sum(counters[model, w, w]["V0"] for w in W)
        ctrl = sum(counters[model, None, w]["V0"] for w in W)
        check(
            p1["group_V0_of_150"] == groups
            and p1["verdict"] == verdict(total >= 855 and all(v >= 143 for v in groups.values())),
            "P1 disagreement.",
        )
        for word, count in groups.items():
            interval(p1["group_V0_rates"][word], count, 150)
        for arm, num, den in (("match", match, 180), ("mismatch", total, 900), ("control", ctrl, 180)):
            interval(p1["V0"][arm], num, den)
        near(p1["mismatch_minus_match"], total / 900 - match / 180)
        near(p1["mismatch_minus_control"], total / 900 - ctrl / 180)
        descriptive = []
        conservative = []
        for w in W:
            c = counters[model, w, w]
            control = counters[model, None, w]
            k = sum(c[name] for name in VISIBLE)
            unknown = sum(c[name] for name in UNOBS)
            upper = k + unknown
            check(
                p2["matched"][w]
                == {
                    "visible": k,
                    "unknown": unknown,
                    "scheduled": 30,
                    "upper_success_count": upper,
                    "descriptive": k <= 15,
                    "interpretable_low_visibility": upper <= 15,
                },
                "P2 cell disagreement.",
            )
            descriptive.append(k <= 15)
            conservative.append(upper <= 15)
            tests["P2_visibility"][model + "/" + w] = bt(upper, 30, "less")
            tests["matched_vs_control"][model + "/" + w] = ft(c["f_input"], 30, control["f_input"], 30)
        check(
            any(descriptive) == p2["descriptive_any_at_most_15"]
            and any(conservative) == p2["interpretable_any_at_most_15"],
            "P2 description mismatch.",
        )
        novel_counts = {w: counters[model, w, w]["f_assigned"] for w in W[2:]}
        hist = sum(counters[model, w, w]["f_historical"] for w in W[2:])
        nw = sum(counters[model, w, w]["f_wrong"] for w in W[2:])
        corr = sum(novel_counts.values())
        old = {w: counters[model, w, w]["f_historical"] for w in W[:2]}
        check(
            p3
            == {
                "verdict": verdict(
                    all(v >= 5 for v in novel_counts.values()) and nw == 0 and corr > hist
                ),
                "novel_per_30": novel_counts,
                "novel_assigned": corr,
                "novel_historical": hist,
                "novel_wrong": nw,
                "sheen_replication_per_30": old,
            },
            "P3 disagreement.",
        )
        dis = [c for (mm, a, u), c in counters.items() if mm == model and a and T[a] != T[u]]
        og = {k: sum(c["origin_" + k] for c in dis) for k in keys_origin}
        check(
            m["distinct_initial_mismatch"] == og
            and m["historical_in_distinct_mismatch"] == sum(c["f_historical"] for c in dis),
            "Mechanism disagreement.",
        )
        tests["sheen_vs_nonsheen"][model] = ft(sum(old.values()), 60, hist, 120)
        tests["assigned_vs_historical"][model] = bt(corr, corr + hist, "greater")
        tests["assignment_vs_input"][model] = bt(
            og["assignment"], og["assignment"] + og["input"], "greater"
        )
    check(tests.keys() == report["tests"].keys(), "Test families mismatch.")
    for family, ps in tests.items():
        original = report["tests"][family]
        check(ps.keys() == original.keys(), "Test multiplicity mismatch.")
        ordered = sorted(ps, key=ps.get)
        adjusted = {}
        for i, key in enumerate(ordered):
            adjusted[key] = min(1.0, max(ps[ordered[j]] * (len(ordered) - j) for j in range(i + 1)))
            near(original[key]["p"], ps[key])
            near(original[key]["holm"], adjusted[key])
        if family == "P2_visibility":
            for model in M:
                check(
                    report["models"][model]["P2"]["inferential_verdict"]
                    == verdict(any(p <= 0.05 for k, p in adjusted.items() if k.startswith(model + "/"))),
                    "P2 inferential disagreement.",
                )
