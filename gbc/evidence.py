"""Replay the read-only journal, verify every attempt, and reconstruct slot outcomes."""

from collections import Counter
import json
import sqlite3
from .authorization import check, manifest_limits
from .classify import classify
from .design import MODELS, ROOT, neutral, pretty, schedule, sha
from .independent import evaluate
from .journal import atomic, exclusive
from .analysis import analyze
from .independent import compare_report


def evidence(folder, independent=False):
    rows = schedule()
    definitions = {r["id"]: r for r in rows}
    definitions.update(
        {
            f"compat-{i}": {"id": f"compat-{i}", "model": m, "input": None, "assigned": None}
            for i, m in enumerate(MODELS, 1)
        }
    )
    db = sqlite3.connect((folder / "ledger.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)
    try:
        check(
            db.execute("PRAGMA integrity_check").fetchone()[0] == "ok",
            "Journal database integrity failed.",
        )
        events = db.execute("SELECT seq,kind,slot,n,payload FROM event ORDER BY seq").fetchall()
    finally:
        db.close()
    check(
        events
        and events[0][1:4] == ("authorization", "study", 0)
        and sum(e[1] == "authorization" for e in events) == 1,
        "Missing or duplicate execution authorization.",
    )
    manifest = json.loads(events[0][4])
    caps = manifest_limits(manifest)
    state = {}
    ids = set()
    accepted = {}
    record_files = set()
    compat = set()
    pending = set()
    ack = set()
    retry_counts = Counter()
    errors = Counter()
    costs = [0, 0]
    meters = Counter()
    sequence = 0
    code = lambda x: sha(x)
    for expected_seq, (seq, kind, sid, n, payload) in enumerate(events, 1):
        check(seq == expected_seq, "Journal sequence gap.")
        if kind == "authorization":
            continue
        check(sid in definitions and type(n) is int and n in (1, 2), "Unknown trial or attempt.")
        r = definitions[sid]
        model = r["model"]
        key = (sid, n)
        d = json.loads(payload)
        directory = folder / "attempts" / f"{sid}.{n:02d}"
        iscompat = sid.startswith("compat-")
        if kind == "start":
            check(key not in state and sid not in accepted, "Duplicate admission.")
            check(
                n == 1
                or (
                    (sid, 1) in state
                    and state[sid, 1].get("error") in ("preconnect", "rate_limit")
                    and state[sid, 1].get("finished")
                ),
                "Ineligible re-dispatch.",
            )
            if n == 2:
                retry_counts[model] += 1
                check(retry_counts[model] <= 12, "Retry allowance exceeded.")
            if not iscompat:
                check(compat == set(MODELS), "Primary trial before both neutral preflights.")
                if n == 1:
                    check(
                        r["order"] > sequence, "First-admission order differs from the frozen schedule."
                    )
                    sequence = r["order"]
            body = neutral(model) if iscompat else (ROOT / r["request"]).read_bytes()
            check(
                (directory / "request.bin").read_bytes() == body and d["request_sha256"] == code(body),
                "Request body mismatch.",
            )
            check(
                (d["model"], d["assigned"], d["input"]) == (model, r["assigned"], r["input"]),
                "Journal slot metadata mismatch.",
            )
            # Independent pricing constants and upper bound.
            rates = (1750, 14000) if model == MODELS[0] else (2500, 15000)
            bounds = [len(body) + 1024 + 32768, (len(body) + 1024) * rates[0] + 32768 * rates[1]]
            check(d["reservation"] == bounds, "Reservation mismatch.")
            costs = [a + b for a, b in zip(costs, bounds)]
            check(all(x <= y for x, y in zip(costs, caps)), "Unauthorized financial admission.")
            state[key] = {"start": d, "finished": False}
            pending.add(key)
            continue
        check(key in state, "Attempt event without admission.")
        s = state[key]
        if kind == "ack":
            check(
                s.get("error") in ("ambiguous_transport", "ambiguous_http", "ambiguous_crash")
                and key not in ack
                and d.get("resolution") == "do_not_redispatch",
                "Invalid ambiguity acknowledgment.",
            )
            ack.add(key)
            continue
        check(kind == "finish" and not s["finished"], "Duplicate finalization.")
        raw = (directory / "response.bin").read_bytes()
        rb = (directory / "receipt.json").read_bytes()
        rec = json.loads(rb)
        check(
            code(rb) == d["receipt_sha256"]
            and code(raw) == rec["response_sha256"]
            and rec["request_sha256"] == s["start"]["request_sha256"],
            "Raw receipt hash mismatch.",
        )
        header = directory / "headers.json"
        if header.exists():
            h = json.loads(header.read_bytes())
            check(
                h["status"] == rec["status"] and h["headers"] == rec["headers"],
                "HTTP metadata mismatch.",
            )
        if (directory / "response.partial").exists():
            check(
                (directory / "response.partial").read_bytes() == raw,
                "Partial capture differs from preserved body.",
            )
        path = directory.relative_to(folder).as_posix()
        out = (
            evaluate(raw, rec, r)
            if independent
            else classify(rec["status"], raw, model, r["assigned"], r["input"], rec["transport"])
        )
        check(
            out == rec["classification"] and out["class"] == d["class"] and out["error"] == d["error"],
            "Stored classification mismatch: " + sid,
        )
        out["receipt"] = path
        if out["class"] != "operational":
            check(
                sid not in accepted and out["response_id"] not in ids,
                "Duplicate accepted slot or provider response ID.",
            )
            ids.add(out["response_id"])
        check(
            d["response_id"] == out["response_id"] and d["duplicate_response_id"] is False,
            "Duplicate or inconsistent provider ID.",
        )
        usage = out["usage"] if isinstance(out["usage"], dict) else {}
        p, c, t = (usage.get(k) for k in ("prompt_tokens", "completion_tokens", "total_tokens"))
        known = all(type(x) is int and x >= 0 for x in (p, c, t)) and p + c == t
        ri, ro = (1750, 14000) if model == MODELS[0] else (2500, 15000)
        reservation = s["start"]["reservation"]
        if known:
            charge = [t, p * ri + c * ro]
            accounting = "provider_usage"
            meters["reported_prompt"] += p
            meters["reported_completion"] += c
            meters["usage_nanodollars"] += charge[1]
        elif out["error"] == "preconnect" or (
            rec["status"] in (400, 401, 402, 403, 429)
            and out["error"] in ("rate_limit", "billing", "quota", "credential")
            and not out["response_id"]
        ):
            charge = [0, 0]
            accounting = "explicit_rejection"
        else:
            charge = reservation
            accounting = "held_maximum" if out["class"] == "operational" else "unmetered_response"
            meters["unmetered_held_nanodollars"] += charge[1]
        accounting_stop = (
            bool(known and (p > reservation[0] - 32768 or c > 32768))
            or accounting == "unmetered_response"
        )
        check(
            d["charge"] == charge
            and d["accounting"] == accounting
            and d["accounting_stop"] == accounting_stop,
            "Metering mismatch.",
        )
        costs = [x + y - z for x, y, z in zip(costs, charge, reservation)]
        pending.discard(key)
        s.update(finished=True, error=out["error"], out=out)
        if out["class"] != "operational":
            accepted[sid] = out
        else:
            errors[out["error"]] += 1
        if (
            iscompat
            and out["class"] not in ("operational", "safety", "tool", "refusal")
            and out["finish_reason"] == "stop"
            and known
            and out["visible_bytes"]
        ):
            compat.add(model)
        record_files.add(directory.name)
    check(not pending, "Unsealed attempt. Resume for recovery before final verification.")
    check(
        {p.name for p in (folder / "attempts").iterdir()} == record_files,
        "Orphan or missing receipt directory.",
    )
    latest = {}
    for (sid, n), s in state.items():
        if sid in definitions and not sid.startswith("compat-"):
            latest[sid] = s["out"]
    return (
        rows,
        latest,
        {
            "attempts": len(state),
            "compatibility_attempts": sum(s.startswith("compat-") for s, n in state),
            "operational_attempts": dict(errors),
            "accepted_primary": sum(not sid.startswith("compat-") for sid in accepted),
            "retries_by_model": dict(retry_counts),
            "ambiguous_acknowledgments": sorted(s for s, n in ack),
            "charged_or_reserved_tokens": costs[0],
            "charged_or_reserved_nanodollars": costs[1],
            "meter": dict(meters),
            "authorization": manifest,
        },
    )


def archive(folder, write=False, empirical_only=False):
    rows, obs, work = evidence(folder)
    report = analyze(rows, obs)
    report["operations"] = work
    report["dataset_origin"] = work["authorization"].get("purpose", "registered_execution")
    if empirical_only:
        check(
            report["dataset_origin"] == "registered_execution",
            "Offline fixture journals cannot enter empirical results.",
        )
    path = folder / "analysis.json"
    rr, oo, ww = evidence(folder, True)
    check(ww == work, "Independent operations replay disagrees.")
    compare_report(rr, oo, report)
    if write:
        atomic(path, pretty(report), replace=True)
    check(json.loads(path.read_bytes()) == report, "Saved analysis and primary replay disagree.")
    files = [path, folder / "ledger.sqlite3"] + sorted(
        p for p in (folder / "attempts").rglob("*") if p.is_file() and not p.name.startswith(".pending-")
    )
    sums = "".join(
        sha(p.read_bytes()) + "  " + p.relative_to(folder).as_posix() + "\n" for p in sorted(files)
    ).encode()
    manifest = folder / "EVIDENCE_SHA256SUMS"
    if write:
        atomic(manifest, sums, replace=True)
    check(manifest.read_bytes() == sums, "Evidence file manifest mismatch.")
    return report


def read_run(folder, write=False):
    check((folder / "ledger.sqlite3").is_file(), "No evidence journal at the specified run directory.")
    with exclusive(folder):
        return archive(folder, write, empirical_only=True)
