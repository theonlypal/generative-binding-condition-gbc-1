"""Single event loop, paced admissions, and a shared direct HTTPS connection pool."""

import asyncio
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import os
import re
import time
import httpx
from .authorization import check
from .design import MODELS, ROOT, neutral, schedule, pretty
from .journal import AMBIGUOUS, CIRCUIT, RETRY, atomic, now

CONCURRENCY = 8
INTERVAL = 0.5
ENDPOINT = "https://api.openai.com/v1/chat/completions"
SAFE_HEADERS = {
    "date",
    "content-type",
    "content-encoding",
    "content-length",
    "openai-processing-ms",
    "openai-version",
    "x-request-id",
    "retry-after",
    "retry-after-ms",
}


def header_delay(h, status):
    waits = [0.0]

    def duration(s):
        try:
            return max(0, float(s))
        except (ValueError, TypeError):
            pass
        parts = re.findall(r"(\d+(?:\.\d+)?)(ms|h|m|s)", s or "")
        if parts and "".join(n + u for n, u in parts) == s:
            return sum(float(n) * {"ms": 0.001, "s": 1, "m": 60, "h": 3600}[u] for n, u in parts)
        return 0

    if h.get("retry-after"):
        try:
            waits.append(float(h["retry-after"]))
        except ValueError:
            try:
                waits.append(
                    (
                        parsedate_to_datetime(h["retry-after"]) - datetime.now(timezone.utc)
                    ).total_seconds()
                )
            except (TypeError, ValueError, OverflowError):
                pass
    waits.append(duration(h.get("retry-after-ms")) / 1000)
    for unit in ("requests", "tokens"):
        left = h.get("x-ratelimit-remaining-" + unit)
        if left is not None and left.isdigit() and int(left) < (1 if unit == "requests" else 34500):
            waits.append(duration(h.get("x-ratelimit-reset-" + unit)))
    if status == 429:
        waits.append(2.0)
    return max(waits)


def slots():
    rows = schedule()
    primary = [(r, (ROOT / r["request"]).read_bytes()) for r in rows]
    pre = [
        ({"id": "compat-" + str(i + 1), "model": m, "assigned": None, "input": None}, neutral(m))
        for i, m in enumerate(MODELS)
    ]
    return pre, primary


async def request(client, j, slot, n, body):
    sid = slot["id"]
    start = j.state[sid][1]
    folder = j.location(sid, n)
    status = None
    headers = {}
    issue = None
    partial = folder / "response.partial"
    with partial.open("xb", buffering=0) as sink:
        try:
            async with client.stream("POST", ENDPOINT, content=body) as response:
                status = response.status_code
                headers = {
                    k: v
                    for k, v in response.headers.items()
                    if k in SAFE_HEADERS or k.startswith("x-ratelimit-")
                }
                atomic(
                    folder / "headers.json",
                    pretty({"status": status, "headers": headers, "received_at": now()}),
                )
                async for chunk in response.aiter_raw():
                    sink.write(chunk)
                if headers.get("content-encoding", "identity").lower() != "identity":
                    issue = "protocol"
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            issue = "preconnect" if status is None else "ambiguous_transport"
        except httpx.TransportError:
            issue = "ambiguous_transport"
        finally:
            os.fsync(sink.fileno())
    raw = partial.read_bytes()
    end = j.finalize(sid, n, status, headers, raw, issue, start)
    partial.unlink()
    print(
        f"{sid} attempt {n}: {end['class']}; accounted or held {j.used[0]} tokens / USD {j.used[1] / 1e9:.9f}",
        flush=True,
    )
    return end, header_delay(headers, status)


async def drain(client, j, work, *, interval=INTERVAL, concurrency=CONCURRENCY, send=request):
    """Process dispatch order, not completion order. Known rejections return to the queue tail."""
    from collections import deque

    queue = deque((s, b) for s, b in work if j.eligible(s))
    pending = {}
    deadline = getattr(j, "next_admission", 0.0)
    stopping = None
    try:
        while pending or (queue and not stopping):
            # Handle completions and circuit breakers before admitting more work.
            for task in [t for t in pending if t.done()]:
                slot, body = pending.pop(task)
                end, delay = task.result()
                deadline = max(deadline, time.monotonic() + delay)
                error = end["error"]
                if end["duplicate_response_id"]:
                    stopping = "duplicate_response_id"
                elif error in CIRCUIT or error in AMBIGUOUS or end["accounting_stop"]:
                    stopping = error or "accounting"
                elif error in RETRY:
                    if j.eligible(slot):
                        queue.append((slot, body))
                    else:
                        stopping = "retry_allowance"
            if queue and not stopping and len(pending) < concurrency and time.monotonic() >= deadline:
                slot, body = queue[0]
                if not j.eligible(slot):
                    queue.popleft()
                    continue
                n = j.start(slot, body)
                if n is not None:
                    queue.popleft()
                    task = asyncio.create_task(send(client, j, slot, n, body))
                    pending[task] = (slot, body)
                    deadline = time.monotonic() + interval
                    continue
                if not pending:
                    stopping = "admission_ceiling"
                    break
                # Existing reservations may release capacity. Wait for an actual completion.
                await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                continue
            if pending:
                delay = (
                    max(0, deadline - time.monotonic())
                    if queue and not stopping and len(pending) < concurrency
                    else None
                )
                await asyncio.wait(pending, timeout=delay, return_when=asyncio.FIRST_COMPLETED)
            elif queue and not stopping:
                await asyncio.sleep(max(0, deadline - time.monotonic()))
    finally:
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
    j.next_admission = deadline
    return stopping


async def execute(j, key, compat_only, ack):
    pre, main = slots()
    j.recover({s["id"]: (s, b) for s, b in pre + main})
    if j.state:
        from .evidence import evidence

        evidence(j.folder, independent=True)
    for sid in ack:
        j.acknowledge(sid)
    hold_until = 0.0
    for sid, (_, _, end, done) in j.state.items():
        check(
            not (end["error"] in AMBIGUOUS and not done),
            "Ambiguous attempt requires --acknowledge-ambiguous " + sid,
        )
        check(
            not end["accounting_stop"],
            "Provider usage absent or outside the frozen reservation. Execution suspended.",
        )
        check(
            end["error"] not in ("model_identifier", "protocol"),
            "Provider contract mismatch. Execution suspended.",
        )
        header_file = j.location(sid, j.state[sid][0]) / "headers.json"
        if header_file.exists():
            receipt = json.loads(header_file.read_bytes())
            wait = header_delay(receipt["headers"], receipt["status"])
            # Reset durations are relative to receipt time. An HTTP-date is an absolute deadline.
            raw_retry = receipt["headers"].get("retry-after", "")
            if raw_retry and not raw_retry.replace(".", "", 1).isdigit():
                try:
                    hold_until = max(hold_until, parsedate_to_datetime(raw_retry).timestamp())
                except (ValueError, TypeError, OverflowError):
                    pass
            hold_until = max(
                hold_until, datetime.fromisoformat(receipt["received_at"]).timestamp() + wait
            )
    j.next_admission = time.monotonic() + max(0.0, hold_until - time.time())
    limits = httpx.Limits(max_connections=CONCURRENCY, max_keepalive_connections=CONCURRENCY)
    transport = httpx.AsyncHTTPTransport(retries=0, limits=limits, trust_env=False)
    headers = {
        "Authorization": "Bearer " + key,
        "Content-Type": "application/json",
        "Accept-Encoding": "identity",
    }
    async with httpx.AsyncClient(
        transport=transport,
        headers=headers,
        trust_env=False,
        follow_redirects=False,
        timeout=httpx.Timeout(300, connect=20, pool=20),
    ) as client:
        stop = await drain(client, j, pre, concurrency=1)
        if stop:
            return stop
        for slot, _ in pre:
            sid = slot["id"]
            state = j.state.get(sid)
            check(state and state[2], "Neutral preflight incomplete.")
            receipt = json.loads((j.location(sid, state[0]) / "receipt.json").read_bytes())
            out = receipt["classification"]
            check(
                out["class"] not in ("operational", "safety", "refusal", "tool")
                and out["finish_reason"] == "stop"
                and out["usage"]
                and out["visible_bytes"]
                and out["returned_model"] == slot["model"],
                "Neutral compatibility preflight failed. Primary dispatch disabled.",
            )
        if not compat_only:
            return await drain(client, j, main)
    return None
