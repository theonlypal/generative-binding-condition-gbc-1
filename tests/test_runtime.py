"""Exercise the real ledger, pacing and capture boundary using local, injected HTTP responses."""

import asyncio
import io
from contextlib import redirect_stdout
from contextlib import contextmanager
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import httpx
from gbc.authorization import check_tariff, manifest_limits
from gbc.design import MODELS, compact, reserve
from gbc.evidence import archive, evidence
from gbc.journal import Journal, exclusive
from gbc.runtime import drain, header_delay, request, slots
from test_protocol import manifest, response


class Stream(httpx.AsyncByteStream):
    def __init__(self, body):
        self.body = body

    async def __aiter__(self):
        yield self.body[:5]
        yield self.body[5:]


@contextmanager
def ledger(limit=None):
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        m = manifest()
        actual = limit or manifest_limits(m)
        if limit:
            m.update(token_ceiling=limit[0], usd_ceiling=str(limit[1] / 1e9))
        j = Journal(folder, m, actual)
        try:
            yield j, folder
        finally:
            j.close()


def finish(j, r, n, raw, status=200, transport=None):
    return j.finalize(r["id"], n, status, {}, raw, transport, j.state[r["id"]][1])


def compatibility(j):
    pre, _ = slots()
    for r, body in pre:
        n = j.start(r, body)
        finish(j, r, n, response(r, "OK"))


class Runtime(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(io.StringIO()))

    @classmethod
    def setUpClass(cls):
        cls.pre, cls.main = slots()

    def test_budget_reserves_all_inflight_and_releases(self):
        r, b = self.main[0]
        t, c = reserve(r["model"], b)
        with ledger((t, c)) as (j, _):
            n = j.start(r, b)
            self.assertEqual(j.used, [t, c])
            self.assertIsNone(j.start(*self.main[1]))
            done = finish(j, r, n, response(r, "x"))
            self.assertEqual(done["accounting"], "provider_usage")
            self.assertEqual(j.used[0], 66)
            self.assertFalse(j.eligible(r))
            with self.assertRaises(ValueError):
                j.start(r, b)

    def test_concurrent_writers_and_journal_immutability(self):
        import sqlite3

        with ledger() as (j, folder):
            with exclusive(folder), self.assertRaises(ValueError), exclusive(folder):
                pass
            with self.assertRaises(sqlite3.DatabaseError):
                j.db.execute("DELETE FROM event")

    def test_ambiguous_resume_partial_and_seal_recovery(self):
        with ledger() as (j, _):
            r, b = self.main[0]
            n = j.start(r, b)
            p = j.location(r["id"], n)
            (p / "response.partial").write_bytes(b"interrupted")
            j.recover({r["id"]: (r, b)})
            self.assertEqual(j.state[r["id"]][2]["error"], "ambiguous_crash")
            self.assertFalse(j.eligible(r))
            self.assertEqual((p / "response.bin").read_bytes(), b"interrupted")
            self.assertEqual(tuple(j.used), reserve(r["model"], b))
            j.acknowledge(r["id"])
            with self.assertRaises(ValueError):
                j.start(r, b)
            with self.assertRaises(ValueError):
                j.acknowledge(r["id"])
            r, b = self.main[1]
            n = j.start(r, b)
            with patch.object(j, "accept_seal", side_effect=OSError("offline crash")):
                with self.assertRaises(OSError):
                    finish(j, r, n, response(r, "yes"))
            j.recover({r["id"]: (r, b)})
            self.assertIsNone(j.state[r["id"]][2]["error"])

    def test_billing_quota_and_ambiguous_are_circuits(self):
        for status, body, expected in [
            (402, {"error": {"code": "billing_hard_limit"}}, "billing"),
            (429, {"error": {"code": "insufficient_quota"}}, "quota"),
            (502, {}, "ambiguous_http"),
        ]:
            with ledger() as (j, _):

                async def local(client, j, r, n, b):
                    return finish(j, r, n, compact(body), status), 0

                halt = asyncio.run(drain(None, j, self.main[:4], interval=0, concurrency=1, send=local))
                self.assertEqual(halt, expected)
                self.assertEqual(len(j.state), 1)
                self.assertFalse(j.eligible(self.main[0][0]))

    def test_retry_bounds_and_unsuccessful_rejection(self):
        with ledger() as (j, _):
            for r, b in self.main[::2][:13]:
                n = j.start(r, b)
                finish(j, r, n, b"", "", transport="preconnect")
                if j.retries.get(r["model"], 0) < 12:
                    n = j.start(r, b)
                    self.assertEqual(n, 2)
                    finish(j, r, n, response(r, ""))
                self.assertFalse(j.eligible(r))

    def test_retry_after_and_tariff(self):
        self.assertEqual(header_delay({"retry-after": "8"}, 429), 8)
        self.assertEqual(
            header_delay(
                {"x-ratelimit-remaining-tokens": "0", "x-ratelimit-reset-tokens": "1m23ms"}, 200
            ),
            60.023,
        )
        self.assertEqual(header_delay({"retry-after-ms": "3000"}, 429), 3)
        check_tariff(MODELS[0], "| Input | $1.75 | 1M tokens |\n| Output | $14 | 1M tokens |\n")
        with self.assertRaises(ValueError):
            check_tariff(MODELS[0], "| Input | $1.75 | 1M tokens |\n| Output | $15 | 1M tokens |")

    def test_actual_transport_capture_replay_and_ambiguous_read(self):
        with ledger() as (j, folder):
            compatibility(j)
            r, b = self.main[0]
            raw = response(r, " \u200b")

            async def local_http():
                calls = []

                def handler(req):
                    calls.append(req.content)
                    if len(calls) == 1:
                        return httpx.Response(
                            429, stream=Stream(b'{"error":{"code":"rate_limit_exceeded"}}')
                        )
                    return httpx.Response(
                        200,
                        stream=Stream(raw),
                        headers={"x-request-id": "offline-test", "authorization": "secret"},
                    )

                async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:

                    async def no_wait(*args):
                        e, _ = await request(*args)
                        return e, 0

                    halt = await drain(client, j, [(r, b)], interval=0, concurrency=1, send=no_wait)
                self.assertIsNone(halt)
                self.assertEqual(calls, [b, b])

            asyncio.run(local_http())
            p = j.location(r["id"], 2)
            self.assertEqual((p / "request.bin").read_bytes(), b)
            self.assertEqual((p / "response.bin").read_bytes(), raw)
            self.assertNotIn("authorization", json.loads((p / "receipt.json").read_bytes())["headers"])
            # Checkpoint the database before hashing the portable snapshot.
            j.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            report = archive(folder, True)
            self.assertEqual(report["valid"], 1)
            self.assertFalse(report["complete"])
            archive(folder)
            (p / "response.bin").write_bytes(raw + b" ")
            with self.assertRaises(ValueError):
                evidence(folder, True)

    def test_duplicate_accepted_provider_id_rejected(self):
        with ledger() as (j, folder):
            compatibility(j)
            for r, b in self.main[:2]:
                n = j.start(r, b)
                finish(j, r, n, response(r, "x", ident="offline-duplicate"))
            with self.assertRaisesRegex(ValueError, "Duplicate accepted"):
                evidence(folder, True)

    def test_prior_compatibility_is_required_in_raw_evidence(self):
        with ledger() as (j, folder):
            r, b = self.main[0]
            n = j.start(r, b)
            finish(j, r, n, response(r, "x"))
            with self.assertRaisesRegex(ValueError, "before both neutral"):
                evidence(folder, True)

    def test_partial_response_timeout_keeps_status_headers_and_bytes(self):
        class Broken(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b'{"id":'
                raise httpx.ReadTimeout("offline timeout")

        with ledger() as (j, folder):
            r, b = self.main[0]
            n = j.start(r, b)

            async def once():
                async with httpx.AsyncClient(
                    transport=httpx.MockTransport(lambda req: httpx.Response(200, stream=Broken()))
                ) as client:
                    return await request(client, j, r, n, b)

            end, _ = asyncio.run(once())
            self.assertEqual(end["error"], "ambiguous_transport")
            p = j.location(r["id"], n)
            self.assertEqual((p / "response.bin").read_bytes(), b'{"id":')
            self.assertEqual(json.loads((p / "receipt.json").read_bytes())["status"], 200)
            self.assertFalse(j.eligible(r))
