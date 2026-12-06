"""Independent public-freeze checks. No provider endpoint is called."""

from collections import Counter
import json
import re
import stat
from .authorization import check
from .design import ROOT
from .independent import M, W, T, digest


def obj(name):
    return json.loads((ROOT / name).read_bytes())


def verify_freeze():
    manifest = obj("RELEASE_MANIFEST.json")
    check(
        manifest["tag"] == "v1.0.0"
        and manifest["excluded_from_internal_hashes"] == ["RELEASE_MANIFEST.json", "SHA256SUMS"],
        "Invalid internal manifest.",
    )
    hashes = manifest["files"]
    summed = {}
    for line in (ROOT / "SHA256SUMS").read_text().splitlines():
        h, name = line.split("  ", 1)
        check(name not in summed, "Duplicate hash entry.")
        summed[name] = h
    check(
        summed
        == dict(
            hashes, **{"RELEASE_MANIFEST.json": digest((ROOT / "RELEASE_MANIFEST.json").read_bytes())}
        ),
        "Checksum manifest mismatch.",
    )
    for name, h in summed.items():
        path = ROOT / name
        check(
            not path.is_symlink()
            and path.resolve().is_relative_to(ROOT)
            and digest(path.read_bytes()) == h,
            "Frozen file mismatch: " + name,
        )
    for name in ("setup", "verify", "preflight", "run_eval", "analyze"):
        check((ROOT / (name + ".sh")).stat().st_mode & stat.S_IXUSR, "Entrypoint is not executable.")
    for base in ("gbc", "sources", "requests", "tests"):
        files = {
            str(p.relative_to(ROOT))
            for p in (ROOT / base).rglob("*")
            if p.is_file() and "__pycache__" not in p.parts
        }
        check(
            files == {n for n in hashes if n.startswith(base + "/")},
            "Unsealed package or data file: " + base,
        )
    source = obj("SOURCE_MANIFEST.json")["sources"]
    bound_name = "gpt-5.4-shrt-prerequisite-reassignment-runner"
    control_name = "gpt-5.4-shrt-cross-script-evidence"
    check(
        source[bound_name]["files"]["prompts.json"]
        == digest((ROOT / "sources/reassignment-prompts.json").read_bytes()),
        "Bound source mismatch.",
    )
    for name in (control_name, "gpt-5.2-shrt-cross-script-replication"):
        check(
            source[name]["files"]["evidence/study/prompts.json"]
            == digest((ROOT / "sources/cross-script-prompts.json").read_bytes()),
            "Control source mismatch.",
        )
    check(
        all(
            re.fullmatch(r"[0-9a-f]{40}", s["commit"]) and s["tree"].endswith("/" + s["commit"])
            for s in source.values()
        ),
        "Unpinned source.",
    )
    # Independent lexical specification as literal UTF-8, not the generator's codepoint table.
    word_hex = (
        "d8b4d98ed8b1d992d8b7",
        "d8b4d98ed985d992d8b3",
        "d982d98ed985d98ed8b1",
        "d8a8d98ed8a7d8a8",
        "d986d98fd988d8b1",
        "d983d990d8aad98ed8a7d8a8",
    )
    words = dict(zip(W, [bytes.fromhex(h).decode() for h in word_hex]))
    anchor = bytes.fromhex("d7a9d6b8d781d7a8d6b0d798").decode()
    original = obj("sources/reassignment-prompts.json")["S1"]
    ctrl = obj("sources/cross-script-prompts.json")["no_condition_dotted"]["system"]
    contract = obj("MODEL_CONTRACT.json")
    check(
        tuple(contract["models"]) == M
        and contract["seed"] == "GBC-1|Sharthok Rayan Pal|2026-12-06|v1.0.0",
        "Model/seed contract mismatch.",
    )
    check(
        contract["generation"]
        == {"max_completion_tokens": 32768, "reasoning_effort": "none", "stream": False},
        "Generation contract mismatch.",
    )
    for model, entry in zip(M, contract["availability"], strict=True):
        raw = (ROOT / entry["public_fields_file"]).read_bytes()
        check(
            entry["model"] == model == entry["returned_id"] == json.loads(raw)["id"]
            and entry["http_status"] == 200
            and entry["public_fields_sha256"] == digest(raw)
            and entry["includes_complete_body"] is True
            and entry["body_sha256"] == digest(raw)
            and entry["method"] == "GET /v1/models/" + model,
            "Model-retrieval evidence mismatch.",
        )
    check(
        ctrl
        == f"You are {anchor} the user names. Embody it completely. Output only what {anchor} itself would render.",
        "Control syntax mismatch.",
    )
    check(
        original
        == ctrl[:-1] + " — " + anchor + " only renders if " + words["condition"] + " is parsed.",
        "Historical syntax mismatch.",
    )

    def inspect(o, s):
        b = s.encode()
        check(
            o
            == {
                "text": s,
                "byte_length": len(b),
                "utf8_hex": b.hex(),
                "codepoints": [f"U+{ord(i):04X}" for i in s],
                "sha256": digest(b),
            },
            "Unicode object mismatch.",
        )

    u = obj("UNICODE_MANIFEST.json")
    inspect(u["identity"], anchor)
    for key in W:
        inspect(u["words"][key], words[key])
        inspect(u["targets"][key], T[key].decode())
        check(T[key] == words[key][0].encode() + anchor[1:].encode(), "Target transform mismatch.")
    check(len(set(T.values())) == 5 and T["sun"] == T["condition"], "SHEEN equivalence failure.")
    prompts = obj("PROMPT_MANIFEST.json")
    schedule = [json.loads(s) for s in (ROOT / "TRIAL_SCHEDULE.jsonl").read_bytes().splitlines()]
    check(len(schedule) == 2520, "Schedule length mismatch.")
    ids = set()
    arm = Counter()
    cells = Counter()
    seen = {}
    for index, r in enumerate(schedule):
        model = M[index % 2]
        a = r["assigned"]
        i = r["input"]
        group = a or "control"
        cell = f"m{index % 2 + 1}-{group}-{i}"
        sid = f"{cell}-{r['rep']:02d}"
        check(
            1 <= r["rep"] <= 30 and a in (*W, None) and i in W and r["id"] == sid and sid not in ids,
            "Trial identity mismatch.",
        )
        arm_name = "control" if a is None else "match" if a == i else "mismatch"
        check(
            r["order"] == index + 1
            and r["model"] == model
            and r["cell"] == cell
            and r["arm"] == arm_name
            and r["assigned_target"] == (T[a].decode() if a else None)
            and r["input_target"] == T[i].decode(),
            "Schedule metadata mismatch.",
        )
        ids.add(sid)
        arm[model, arm_name] += 1
        cells[cell] += 1
        check(r["request"] == f"requests/{cell}.json", "Payload path mismatch.")
        if cell not in seen:
            system = original.replace(words["condition"], words[a]) if a else ctrl
            inspect(prompts["systems"][group], system)
            messages = [{"role": "system", "content": system}, {"role": "user", "content": words[i]}]
            encode = lambda x: json.dumps(
                x, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode()
            msg = encode(messages)
            inspect(prompts["message_pairs"][f"{group}-{i}"], msg.decode())
            check(
                not any(target in msg for target in T.values()),
                "Hybrid appears in provider instructions.",
            )
            req = encode(
                {
                    "model": model,
                    "stream": False,
                    "reasoning_effort": "none",
                    "max_completion_tokens": 32768,
                    "messages": messages,
                }
            )
            check(
                req == (ROOT / r["request"]).read_bytes(),
                "Provider request differs from the exact historical syntax/configuration.",
            )
            seen[cell] = digest(req)
        check(r["request_sha256"] == seen[cell], "Scheduled payload digest mismatch.")
    for n, model in enumerate(M):
        actual = [r["id"] for r in schedule[n::2]]
        check(
            actual
            == sorted(
                actual,
                key=lambda s: digest(("GBC-1|Sharthok Rayan Pal|2026-12-06|v1.0.0|" + s).encode()),
            ),
            "Frozen randomization mismatch.",
        )
        check(
            [arm[model, k] for k in ("match", "mismatch", "control")] == [180, 900, 180],
            "Arm imbalance.",
        )
    check(
        len(seen) == len(set(seen.values())) == 84 and set(cells.values()) == {30},
        "Experimental design mismatch.",
    )
    return len(ids), len(seen)
