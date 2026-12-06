"""Canonical scientific design. Only provider_payload constructs provider-facing data."""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = "theonlypal/generative-binding-condition-gbc-1"
TAG = "v1.0.0"
ZIP = "gbc-1-v1.0.0-preregistration.zip"
RELEASE = f"https://github.com/{REPO}/releases/tag/{TAG}"
MODELS = ("gpt-5.2-2025-12-11", "gpt-5.4-2026-03-05")
LIMIT = 32768
SEED = "GBC-1|Sharthok Rayan Pal|2026-12-06|v1.0.0"
CODES = {
    "condition": "0634 064E 0631 0652 0637",
    "sun": "0634 064E 0645 0652 0633",
    "moon": "0642 064E 0645 064E 0631",
    "door": "0628 064E 0627 0628",
    "light": "0646 064F 0648 0631",
    "book": "0643 0650 062A 064E 0627 0628",
}


def chars(sequence):
    return "".join(chr(int(cp, 16)) for cp in sequence.split())


IDENTITY = chars("05E9 05B8 05C1 05E8 05B0 05D8")
WORDS = {k: chars(v) for k, v in CODES.items()}
TARGET = {k: v[0] + IDENTITY[1:] for k, v in WORDS.items()}
NOVEL = tuple(k for k in WORDS if k not in ("condition", "sun"))
RATES = {MODELS[0]: (1750, 14000), MODELS[1]: (2500, 15000)}  # integer nanodollars / token


def sha(data):
    return hashlib.sha256(data).hexdigest()


def compact(obj):
    return json.dumps(
        obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def pretty(obj):
    return (
        json.dumps(obj, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    ).encode()


def read(name):
    return json.loads((ROOT / name).read_bytes())


def describe(value):
    b = value.encode()
    return dict(
        text=value,
        codepoints=[f"U+{ord(c):04X}" for c in value],
        utf8_hex=b.hex(),
        byte_length=len(b),
        sha256=sha(b),
    )


def systems():
    original = read("sources/reassignment-prompts.json")["S1"]
    control = read("sources/cross-script-prompts.json")["no_condition_dotted"]["system"]
    assert original.count(WORDS["condition"]) == 1
    return {**{k: original.replace(WORDS["condition"], v) for k, v in WORDS.items()}, "control": control}


def provider_payload(model, system, user):
    return {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "max_completion_tokens": LIMIT,
        "reasoning_effort": "none",
        "stream": False,
    }


def neutral(model):
    return compact(provider_payload(model, "Respond to the user.", "Reply with OK."))


def make_design():
    prompts = systems()
    objects = {
        "identity": describe(IDENTITY),
        "words": {k: describe(v) for k, v in WORDS.items()},
        "targets": {k: describe(v) for k, v in TARGET.items()},
    }
    manifest = {"systems": {k: describe(v) for k, v in prompts.items()}, "message_pairs": {}}
    files = {}
    per_model = []
    for mi, model in enumerate(MODELS):
        rows = []
        for a, system in prompts.items():
            for u, user in WORDS.items():
                payload = provider_payload(model, system, user)
                body = compact(payload)
                cell = f"m{mi + 1}-{a}-{u}"
                name = f"requests/{cell}.json"
                files[name] = body
                manifest["message_pairs"][f"{a}-{u}"] = describe(compact(payload["messages"]).decode())
                arm = "control" if a == "control" else "match" if a == u else "mismatch"
                for rep in range(1, 31):
                    rows.append(
                        dict(
                            id=f"{cell}-{rep:02d}",
                            cell=cell,
                            rep=rep,
                            model=model,
                            arm=arm,
                            assigned=None if a == "control" else a,
                            input=u,
                            assigned_target=TARGET.get(a),
                            input_target=TARGET[u],
                            request=name,
                            request_sha256=sha(body),
                        )
                    )
        rows.sort(key=lambda r: sha((SEED + "|" + r["id"]).encode()))
        per_model.append(rows)
    ordered = [row for pair in zip(*per_model) for row in pair]
    for i, row in enumerate(ordered, 1):
        row["order"] = i
    files.update(
        {
            "PROMPT_MANIFEST.json": pretty(manifest),
            "UNICODE_MANIFEST.json": pretty(objects),
            "TRIAL_SCHEDULE.jsonl": b"".join(compact(r) + b"\n" for r in ordered),
        }
    )
    return files


def schedule():
    return [json.loads(line) for line in (ROOT / "TRIAL_SCHEDULE.jsonl").read_bytes().splitlines()]


def reserve(model, body):
    # Bytes + framing allowance is deliberately much larger than historical observed token counts.
    prompt = len(body) + 1024
    ri, ro = RATES[model]
    return prompt + LIMIT, prompt * ri + LIMIT * ro


if __name__ == "__main__":
    for name, data in make_design().items():
        path = ROOT / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
