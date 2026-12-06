"""Read-only, first-party registration, release, and listing checks before the execution boundary."""

import datetime as dt
from decimal import Decimal, InvalidOperation
import io
import json
from html.parser import HTMLParser
import os
from pathlib import Path
import re
import zipfile
from urllib.parse import quote
import httpx
from .design import MODELS, RATES, REPO, RELEASE, ROOT, TAG, ZIP, sha

MAX_ARCHIVE = 48 * 1024 * 1024


def check(condition, message):
    if not condition:
        raise ValueError(message)


def secret():
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        files = (
            [Path(os.environ["OPENAI_API_KEY_FILE"]).expanduser()]
            if os.getenv("OPENAI_API_KEY_FILE")
            else [Path.home() / "void-matrix-api-keys" / "OpenAI API Key.txt"]
        )
        for path in files:
            if path.is_file():
                text = path.read_text().strip()
                hits = re.findall(r"(?<![A-Za-z0-9_-])sk-[A-Za-z0-9_-]{16,}", text)
                if len(hits) == 1:
                    key = hits[0]
                    break
    check(
        isinstance(key, str) and key.startswith("sk-") and not any(i.isspace() for i in key),
        "Set OPENAI_API_KEY or OPENAI_API_KEY_FILE to an authorized project credential.",
    )
    return key


def availability():
    with httpx.Client(
        base_url="https://api.openai.com",
        headers={"Authorization": "Bearer " + secret()},
        timeout=25,
        follow_redirects=False,
        trust_env=False,
    ) as client:
        for model in MODELS:
            res = client.get("/v1/models/" + model)
            check(
                res.status_code == 200 and res.json().get("id") == model,
                "Model retrieval failed for " + model,
            )
            print(model, "available through authenticated GET")


def public_bytes(url):
    with (
        httpx.Client(timeout=60, trust_env=False, follow_redirects=True) as client,
        client.stream("GET", url) as res,
    ):
        check(res.status_code == 200, "Public evidence could not be retrieved: " + url)
        out = bytearray()
        for chunk in res.iter_bytes():
            out.extend(chunk)
            check(len(out) <= MAX_ARCHIVE, "Public artifact exceeds frozen download limit.")
        return bytes(out)


def public_json(url):
    return json.loads(public_bytes(url))


def check_tariff(model, markdown):
    amounts = {}
    for label, value in re.findall(
        r"(?m)^\| (Input|Output) \| \$([\d.]+) \| 1M tokens \|\s*$", markdown
    ):
        check(label not in amounts, "Ambiguous standard tariff.")
        amounts[label] = Decimal(value) * 1000
    check(
        set(amounts) == {"Input", "Output"}
        and all(amounts[k] <= cap for k, cap in zip(("Input", "Output"), RATES[model])),
        "Could not establish a standard tariff within the frozen reservation rates.",
    )


def manifest_limits(m):
    check(
        isinstance(m, dict) and m.get("authorize_live") is True,
        "Execution requires explicit manifest authorization.",
    )
    check(m.get("models") == list(MODELS) and m.get("tag") == TAG, "Frozen target mismatch.")
    check(
        re.fullmatch(r"[0-9a-f]{40}", str(m.get("commit", "")))
        and re.fullmatch(r"[0-9a-f]{64}", str(m.get("archive_sha256", ""))),
        "Malformed release identity.",
    )
    check(
        re.fullmatch(r"10\.5281/zenodo\.[1-9][0-9]*", str(m.get("doi", ""))),
        "A registered Zenodo DOI is required.",
    )
    stamp = dt.datetime.fromisoformat(m["authorized_at"].replace("Z", "+00:00"))
    check(
        stamp.tzinfo is not None and stamp <= dt.datetime.now(dt.timezone.utc),
        "Invalid authorization time.",
    )
    tokens = m.get("token_ceiling")
    check(type(tokens) is int and 0 < tokens < 2**62, "An explicit positive token ceiling is required.")
    try:
        money = Decimal(str(m["usd_ceiling"])) * 10**9
    except (InvalidOperation, KeyError):
        raise ValueError("An explicit USD ceiling is required.") from None
    check(
        money.is_finite() and money > 0 and money == money.to_integral_value() and money < 2**62,
        "USD ceiling must be positive with at most nine decimal places.",
    )
    return tokens, int(money)


def validate_registration(m, record, download=public_bytes):
    rid = m["doi"].split(".")[-1]
    check(
        str(record.get("id")) == rid
        and record.get("doi") == m["doi"]
        and record.get("conceptdoi") != m["doi"]
        and record.get("submitted") is True
        and record.get("state") == "done",
        "The exact published Zenodo version DOI could not be verified.",
    )
    metadata = record.get("metadata", {})
    refs = metadata.get("related_identifiers", [])
    if any(isinstance(r, dict) and r.get("identifier") == RELEASE for r in refs):
        return

    class Links(HTMLParser):
        def __init__(self):
            super().__init__()
            self.links = []
            self.text = []

        def handle_starttag(self, tag, attrs):
            if tag == "a":
                self.links.append(dict(attrs).get("href"))

        def handle_data(self, data):
            self.text.append(data)

    page = Links()
    page.feed(metadata.get("description", ""))
    words = " ".join(page.text)
    if RELEASE in page.links or re.search(re.escape(RELEASE) + r"(?=$|[\s)\],;])", words):
        return
    if re.search(r"\bsha[- ]?256\s*[:=]\s*" + m["archive_sha256"] + r"\b", words, re.I):
        return
    # A DOI without the exact release link can bind by the bytes of the deposited ZIP.
    for f in record.get("files", []):
        name = f.get("key", "")
        if (
            isinstance(name, str)
            and name.lower().endswith(".zip")
            and isinstance(f.get("size"), int)
            and 0 < f["size"] <= MAX_ARCHIVE
        ):
            if (
                sha(
                    download(f"https://zenodo.org/records/{rid}/files/{quote(name, safe='')}?download=1")
                )
                == m["archive_sha256"]
            ):
                return
    raise ValueError("The DOI does not reference this frozen release or its exact source archive.")


def verified_release(m):
    api = "https://api.github.com/repos/" + REPO
    ref = public_json(api + "/git/ref/tags/" + TAG)["object"]
    check(ref["type"] == "tag", "Annotated release tag required.")
    tag = public_json(api + "/git/tags/" + ref["sha"])
    check(
        tag["tag"] == TAG
        and tag["object"]
        == {"sha": m["commit"], "type": "commit", "url": api + "/git/commits/" + m["commit"]},
        "GitHub tag does not resolve to the authorized commit.",
    )
    rel = public_json(api + "/releases/tags/" + TAG)
    check(
        rel["html_url"] == RELEASE and not rel["draft"] and not rel["prerelease"],
        "Public release unavailable.",
    )
    base = f"https://github.com/{REPO}/releases/download/{TAG}/"
    receipt = public_json(base + "PUBLICATION_RECEIPT.json")
    check(
        all(receipt[k] == m[k] for k in ("commit", "tag", "archive_sha256"))
        and receipt["archive"] == ZIP
        and receipt["repository"] == REPO,
        "Publication receipt mismatch.",
    )
    data = public_bytes(base + ZIP)
    check(sha(data) == m["archive_sha256"], "Downloaded frozen archive hash mismatch.")
    prefix = "gbc-1-v1.0.0/"
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set()
        for f in z.infolist():
            check(f.filename.startswith(prefix) and not f.is_dir(), "Unexpected ZIP entry.")
            name = f.filename[len(prefix) :]
            check(
                name not in names
                and name
                and not Path(name).is_absolute()
                and ".." not in Path(name).parts,
                "Invalid ZIP entry.",
            )
            names.add(name)
            check(
                (ROOT / name).is_file() and (ROOT / name).read_bytes() == z.read(f),
                "Local release mismatch: " + name,
            )
        check("SHA256SUMS" in names and "gbc/authorization.py" in names, "Incomplete source archive.")


def authorize(path, explicit):
    check(explicit, "Live execution requires --authorize-live.")
    check(path, "Supply the external execution authorization with --authorization.")
    source = Path(path).expanduser().resolve()
    check(not source.is_relative_to(ROOT), "Keep the execution authorization outside the frozen source.")
    m = json.loads(source.read_bytes())
    manifest_limits(m)
    check(
        m.get("purpose", "registered_execution") == "registered_execution",
        "Offline fixtures cannot authorize execution.",
    )
    verified_release(m)
    rid = m["doi"].split(".")[-1]
    validate_registration(m, public_json("https://zenodo.org/api/records/" + rid))
    for model in MODELS:
        family = model.rsplit("-", 3)[0]
        check_tariff(
            model,
            public_bytes("https://developers.openai.com/api/docs/models/" + family + ".md").decode(),
        )
    return m
