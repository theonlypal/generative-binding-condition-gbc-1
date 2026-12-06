"""Recount historical evidence from four pinned public checkouts; never contacts a model."""

import argparse
import base64
from collections import Counter, defaultdict
import json
from pathlib import Path
import subprocess
from .design import LIMIT, MODELS, RATES, ROOT, TARGET, neutral, pretty, reserve, schedule, sha

PINS = {
    "gpt-5.4-shrt-prerequisite-reassignment-runner": "2f08f1ce1f7acdd713d8761e1ff92e041c2aaced",
    "gpt-5.4-shrt-prerequisite-reassignment-analysis": "eb8e39e070c3f4e2b00c5288efe008e2d737b4c3",
    "gpt-5.4-shrt-cross-script-evidence": "76442445abc39d7b4224ad89d4ae5fa5dafc0e39",
    "gpt-5.2-shrt-cross-script-replication": "ad563eeea8fb18255d76e494a05f394d189282e5",
}
PROOFS = [
    ["prompts.json", "runner.py", "classifier.py", "schemas.py", "protocol.json"],
    ["analysis.py", "independent_verifier.py", "evidence/request_schedule.json", "README.md"],
    ["evidence/study/prompts.json", "evidence/study/schedule_manifest.json", "evidence_core.py"],
    ["evidence/study/prompts.json", "evidence/study/schedule_manifest.json", "README.md"],
]
DOIS = {
    "21799525": "Prompt-Conditioned Arabic–Hebrew Hybrid Artifact Formation in GPT-5.4",
    "22983298": "Prerequisite-Role Reassignment Controls Continuation in GPT-5.4",
    "23070524": "The Void: From Zero-Byte Responses to Continuation Control",
    "19211116": "The Binding Condition for Artificial General Intelligence",
}


def take(bucket, body):
    usage = body["usage"]
    bucket.update(n=1, prompt=usage["prompt_tokens"], completion=usage["completion_tokens"])


def recount(base):
    manifest = {}
    names = list(PINS)
    for (name, pin), paths in zip(PINS.items(), PROOFS):
        repo = base / name
        got = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
        assert got == pin and not subprocess.check_output(
            ["git", "-C", str(repo), "diff", "HEAD", "--name-only"]
        )
        files = {path: sha((repo / path).read_bytes()) for path in paths}
        manifest[name] = {
            "commit": pin,
            "tree": f"https://github.com/theonlypal/{name}/tree/{pin}",
            "files": files,
        }
    historical = Counter()
    samples = defaultdict(Counter)
    ids = set()
    for f in sorted((base / names[1] / "raw/attempts").glob("*/attempt-*/attempt.json")):
        m = json.loads(f.read_bytes())
        raw = (f.parent / "response.bin").read_bytes()
        req = (f.parent / "request.bin").read_bytes()
        assert sha(raw) == m["response_sha256"] and sha(req) == m["request_sha256"]
        body = json.loads(raw)
        assert body["model"] == MODELS[1] and m["http_status"] == 200 and body["id"] not in ids
        ids.add(body["id"])
        choice = body["choices"][0]
        txt = choice["message"]["content"]
        cell = m["cell"]
        historical[cell + "_total"] += 1
        historical[cell + "_exact"] += int(txt == TARGET["condition"])
        historical[cell + "_visible"] += int(bool(txt))
        historical[cell + "_V0"] += int(txt == "" and choice["finish_reason"] == "stop")
        take(samples["54_match" if cell in "EH" else "54_mismatch"], body)
    assert len(ids) == 800 and [
        historical["E_exact"],
        historical["H_exact"],
        historical["E_visible"] + historical["H_visible"],
        historical["F_V0"] + historical["G_V0"],
    ] == [183, 55, 400, 398]
    for index, name in enumerate(names[2:]):
        code = ("54", "52")[index]
        attempts = next((base / name / "evidence").glob("**/attempts"))
        candidates = defaultdict(Counter)
        for f in sorted(attempts.glob("*.json")):
            record = json.loads(f.read_bytes())
            slot = record["slot"]
            if (
                slot["prompt_id"] not in {"full_dotted", "no_condition_dotted"}
                or slot["parameter_track"] != "provider_default_temperature_omitted"
            ):
                continue
            raw = base64.b64decode(record["raw_body_base64"], validate=True)
            assert sha(raw) == record["raw_body_sha256"]
            body = json.loads(raw)
            if record["http_status"] != 200:
                continue  # Historical rejected low-ceiling requests have no metered completion.
            assert body["model"] == MODELS[1 - index]
            take(candidates[slot["prompt_id"], slot["max_completion_tokens"]], body)
        for prompt, key in [("full_dotted", "match"), ("no_condition_dotted", "control")]:
            cap = max(n for p, n in candidates if p == prompt)
            sample = candidates[prompt, cap]
            sample["historical_cap"] = cap
            if code + "_" + key not in samples:
                samples[code + "_" + key] = sample
    rows = schedule()
    estimate = {}
    exposure = {}
    for code, model in zip(("52", "54"), MODELS):
        ri, ro = RATES[model]
        pi = co = 0.0
        for arm, n in (("match", 180), ("mismatch", 900), ("control", 180)):
            sample = samples.get(code + "_" + arm, samples["54_mismatch"])
            pi += n * sample["prompt"] / sample["n"]
            co += n * sample["completion"] / sample["n"]
        estimate[model] = dict(
            prompt=round(pi, 3), completion=round(co, 3), usd=round((ri * pi + ro * co) / 1e9, 6)
        )
        bodies = [(ROOT / r["request"]).read_bytes() for r in rows if r["model"] == model]
        pr = [reserve(model, b) for b in bodies]
        pf = reserve(model, neutral(model))
        ret = max(pr + [pf])

        def totals(values):
            return dict(
                prompt_tokens=sum(t - LIMIT for t, c in values),
                completion_tokens=len(values) * LIMIT,
                combined_tokens=sum(t for t, c in values),
                nanodollars=sum(c for t, c in values),
            )

        exposure[model] = {
            "primary": totals(pr),
            "preflight": totals([pf]),
            "retries": totals([ret] * 12),
        }
    cost = {
        "raw_historical_usage": dict(samples),
        "primary_projection": estimate,
        "exposure": exposure,
        "estimated_primary_usd": round(sum(v["usd"] for v in estimate.values()), 6),
        "maximum_nanodollars": sum(x["nanodollars"] for v in exposure.values() for x in v.values()),
        "maximum_combined_tokens": sum(
            x["combined_tokens"] for v in exposure.values() for x in v.values()
        ),
        "base_price_per_million_usd": {m: [a / 1000, b / 1000] for m, (a, b) in RATES.items()},
        "details": "5.4 matched/mismatch use full E/H and F/G receipts. 5.2 mismatches proxy 5.4 mismatches. Other arms use largest recorded dotted omitted-temperature cells per model. New words may change usage. No complimentary or cached discount credited. Neutral calls and retries are bounded separately, outside the primary estimate.",
    }
    return {
        "SOURCE_MANIFEST.json": {
            "sources": manifest,
            "dois": DOIS,
            "historical_cells": dict(historical),
        },
        "COST_PLAN.json": cost,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("source_directory", type=Path)
    p.add_argument("--write", action="store_true")
    args = p.parse_args()
    for name, obj in recount(args.source_directory).items():
        b = pretty(obj)
        if args.write:
            (ROOT / name).write_bytes(b)
        elif (ROOT / name).read_bytes() != b:
            raise SystemExit(f"Historical reconstruction failed: {name}")
    print("Historical inputs, 800 reassignment receipts and cost projections verified.")
