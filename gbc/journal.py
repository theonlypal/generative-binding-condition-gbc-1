"""An append-only event journal and atomically sealed, per-attempt byte receipts."""

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from .authorization import check
from .classify import classify, measured
from .design import LIMIT, RATES, compact, pretty, reserve, sha

RETRY = {"rate_limit", "preconnect"}
AMBIGUOUS = {"ambiguous_transport", "ambiguous_http", "ambiguous_crash"}
CIRCUIT = {"billing", "quota", "credential", "model_identifier", "protocol", "http_error", "accounting"}


def now():
    return datetime.now(timezone.utc).isoformat()


def syncdir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic(path, data, replace=False):
    path = Path(path)
    fd, tmp = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if replace:
            os.replace(tmp, path)
        else:
            os.link(tmp, path)
        syncdir(path.parent)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


@contextmanager
def exclusive(folder):
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (folder / ".lock").open("a+b") as f:
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("This study directory is already locked.") from None
        try:
            yield
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


class Journal:
    def __init__(self, folder, manifest, limits):
        self.folder = Path(folder)
        self.limits = limits
        self.db = sqlite3.connect(self.folder / "ledger.sqlite3", isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;
        CREATE TABLE IF NOT EXISTS event(seq INTEGER PRIMARY KEY, kind TEXT NOT NULL, slot TEXT NOT NULL,
        n INTEGER NOT NULL, payload BLOB NOT NULL, UNIQUE(kind,slot,n));
        CREATE TRIGGER IF NOT EXISTS never_update BEFORE UPDATE ON event BEGIN SELECT RAISE(ABORT,'append only'); END;
        CREATE TRIGGER IF NOT EXISTS never_delete BEFORE DELETE ON event BEGIN SELECT RAISE(ABORT,'append only'); END;
        """)
        if not self.events("authorization"):
            self.add("authorization", "study", 0, manifest)
        check(
            self.events("authorization")[0][2] == manifest,
            "Resume requires the identical authorized manifest.",
        )
        (self.folder / "attempts").mkdir(exist_ok=True)
        self.state = {}
        self.used = [0, 0]
        self.retries = {}
        self.response_ids = set()
        for row in self.db.execute("SELECT kind,slot,n,payload FROM event ORDER BY seq"):
            self.apply(row["kind"], row["slot"], row["n"], json.loads(row["payload"]))

    def close(self):
        self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.db.close()

    def events(self, kind):
        return [
            (r["slot"], r["n"], json.loads(r["payload"]))
            for r in self.db.execute(
                "SELECT slot,n,payload FROM event WHERE kind=? ORDER BY seq", (kind,)
            )
        ]

    def add(self, kind, slot, n, data):
        self.db.execute(
            "INSERT INTO event(kind,slot,n,payload) VALUES(?,?,?,?)", (kind, slot, n, compact(data))
        )
        if hasattr(self, "state"):
            self.apply(kind, slot, n, data)

    def apply(self, kind, slot, n, data):
        if kind == "start":
            self.state[slot] = (n, data, None, False)
            for i, v in enumerate(data["reservation"]):
                self.used[i] += v
            if n > 1:
                self.retries[data["model"]] = self.retries.get(data["model"], 0) + 1
        elif kind == "finish":
            _, start, _, _ = self.state[slot]
            self.state[slot] = (n, start, data, False)
            if data["class"] != "operational":
                self.response_ids.add(data["response_id"])
            for i, v in enumerate(data["charge"]):
                self.used[i] += v - start["reservation"][i]
        elif kind == "ack":
            n, s, e, _ = self.state[slot]
            self.state[slot] = (n, s, e, True)

    def location(self, slot, n):
        return self.folder / "attempts" / f"{slot}.{n:02d}"

    def start(self, slot, body):
        sid = slot["id"]
        model = slot["model"]
        prev = self.state.get(sid)
        n = 1
        if prev:
            old, _, end, _ = prev
            check(
                end is not None and end["error"] in RETRY and old == 1, "Slot is terminal or ambiguous."
            )
            check(self.retries.get(model, 0) < 12, "Frozen model retry allowance exhausted.")
            n = 2
        reservation = reserve(model, body)
        if any(a + b > limit for a, b, limit in zip(self.used, reservation, self.limits)):
            return None
        event = {
            "time": now(),
            "model": model,
            "assigned": slot.get("assigned"),
            "input": slot.get("input"),
            "reservation": list(reservation),
            "request_sha256": sha(body),
        }
        self.add("start", sid, n, event)
        folder = self.location(sid, n)
        folder.mkdir()
        syncdir(folder.parent)
        atomic(folder / "request.bin", body)
        return n

    def finalize(self, sid, n, status, headers, raw, transport, started):
        folder = self.location(sid, n)
        out = classify(status, raw, started["model"], started["assigned"], started["input"], transport)
        receipt = {
            "status": status,
            "headers": headers,
            "transport": transport,
            "received_at": now(),
            "request_sha256": started["request_sha256"],
            "response_sha256": sha(raw),
            "classification": out,
        }
        if not (folder / "response.bin").exists():
            atomic(folder / "response.bin", raw)
        check((folder / "response.bin").read_bytes() == raw, "Response body mismatch.")
        atomic(folder / "receipt.json", pretty(receipt))
        self.accept_seal(sid, n, receipt)
        return self.state[sid][2]

    def accept_seal(self, sid, n, receipt):
        _, start, old, _ = self.state[sid]
        check(old is None, "Duplicate finalization.")
        folder = self.location(sid, n)
        raw = (folder / "response.bin").read_bytes()
        out = classify(
            receipt["status"],
            raw,
            start["model"],
            start["assigned"],
            start["input"],
            receipt["transport"],
        )
        check(
            sha(raw) == receipt["response_sha256"]
            and receipt["classification"] == out
            and sha((folder / "request.bin").read_bytes())
            == start["request_sha256"]
            == receipt["request_sha256"],
            "Receipt integrity error.",
        )
        charge = list(start["reservation"])
        error = out["error"]
        usage = measured(out["usage"])
        accounting = "held_maximum"
        if usage:
            p, c, t = usage
            ri, ro = RATES[start["model"]]
            charge = [t, p * ri + c * ro]
            accounting = "provider_usage"
        elif error == "preconnect" or (
            receipt["status"] in (400, 401, 402, 403, 429)
            and error in ("rate_limit", "billing", "quota", "credential")
            and not out["response_id"]
        ):
            charge = [0, 0]
            accounting = "explicit_rejection"
        elif out["class"] != "operational":
            accounting = "unmetered_response"
        violation = bool(usage and (usage[0] > start["reservation"][0] - LIMIT or usage[1] > LIMIT))
        duplicate = out["class"] != "operational" and out["response_id"] in self.response_ids
        self.add(
            "finish",
            sid,
            n,
            {
                "class": out["class"],
                "error": error,
                "charge": charge,
                "accounting": accounting,
                "response_id": out["response_id"],
                "duplicate_response_id": duplicate,
                "accounting_stop": violation or accounting == "unmetered_response",
                "receipt_sha256": sha((folder / "receipt.json").read_bytes()),
                "time": receipt["received_at"],
            },
        )

    def recover(self, slots):
        for sid, (n, s, end, _) in list(self.state.items()):
            if end:
                continue
            folder = self.location(sid, n)
            folder.mkdir(exist_ok=True)
            if not (folder / "request.bin").exists():
                atomic(folder / "request.bin", slots[sid][1])
            if (folder / "receipt.json").exists():
                self.accept_seal(sid, n, json.loads((folder / "receipt.json").read_bytes()))
                continue
            saved = folder / "response.bin"
            partial = folder / "response.partial"
            meta = folder / "headers.json"
            h = json.loads(meta.read_bytes()) if meta.exists() else {}
            raw = (
                saved.read_bytes()
                if saved.exists()
                else partial.read_bytes()
                if partial.exists()
                else b""
            )
            self.finalize(sid, n, h.get("status"), h.get("headers", {}), raw, "ambiguous_crash", s)

    def acknowledge(self, sid):
        state = self.state.get(sid)
        check(
            state and state[2] and state[2]["error"] in AMBIGUOUS and not state[3],
            "Only an unresolved ambiguous attempt can be acknowledged.",
        )
        self.add("ack", sid, state[0], {"resolution": "do_not_redispatch", "time": now()})

    def eligible(self, slot):
        state = self.state.get(slot["id"])
        if not state:
            return True
        n, s, end, _ = state
        return bool(end and end["error"] in RETRY and n == 1 and self.retries.get(s["model"], 0) < 12)
