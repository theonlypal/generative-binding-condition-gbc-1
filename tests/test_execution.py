"""Exercise neutral + 2,520 scheduled slots across a restart, at the capture boundary, entirely offline."""

import asyncio
from contextlib import redirect_stdout
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import httpx
from gbc.authorization import manifest_limits, validate_registration
from gbc.design import RELEASE, compact
from gbc.evidence import archive, read_run
from gbc.journal import Journal
from gbc.runtime import drain, execute, request, slots
from test_protocol import manifest, response
from test_runtime import Stream


class Execution(unittest.TestCase):
    def test_whole_release_schedule_restarted_from_neutral_preflight(self):
        pre, main = slots()
        by_body = {}
        for r, b in pre + main:
            by_body.setdefault(b, []).append(r)
        seen = {}
        once = False
        calls = 0

        def handler(req):
            nonlocal once, calls
            calls += 1
            body = req.content
            self.assertIn(body, by_body)
            if body == main[4][1] and not once:
                once = True
                return httpx.Response(
                    429, stream=Stream(compact({"error": {"code": "rate_limit_exceeded"}}))
                )
            idx = seen.get(body, 0)
            seen[body] = idx + 1
            # A rejection can change the completion order; provider IDs track calls, not local slots.
            r = by_body[body][idx]
            return httpx.Response(
                200,
                stream=Stream(
                    response(r, "OK" if r["id"].startswith("compat-") else "", ident=f"fixture-{calls}")
                ),
            )

        original = httpx.AsyncClient

        def local_client(**unused):
            return original(transport=httpx.MockTransport(handler))

        async def fast_drain(client, j, work, **kwargs):
            async def fetch(*args):
                result, _ = await request(*args)
                return result, 0

            return await drain(
                client, j, work, interval=0, concurrency=kwargs.get("concurrency", 8), send=fetch
            )

        with (
            tempfile.TemporaryDirectory() as name,
            patch("gbc.runtime.httpx.AsyncClient", local_client),
            patch("gbc.runtime.drain", fast_drain),
            patch("socket.socket.connect", side_effect=AssertionError("network disabled")),
            patch("os.fsync"),
            redirect_stdout(io.StringIO()),
        ):
            folder = Path(name)
            m = manifest()
            caps = manifest_limits(m)
            j = Journal(folder, m, caps)
            # This test accelerates file flushes only. Small durability tests use real fsync and SQLite FULL.
            j.db.execute("PRAGMA synchronous=OFF")
            self.assertIsNone(asyncio.run(execute(j, "offline", True, [])))
            j.close()
            self.assertEqual(calls, 2)
            j = Journal(folder, m, caps)
            j.db.execute("PRAGMA synchronous=OFF")
            self.assertIsNone(asyncio.run(execute(j, "offline", False, [])))
            j.close()
            report = archive(folder, True)
            self.assertEqual((calls, report["valid"]), (2523, 2520))
            self.assertEqual(report["operations"]["operational_attempts"], {"rate_limit": 1})
            self.assertTrue(report["complete"])
            j = Journal(folder, m, caps)
            self.assertIsNone(asyncio.run(execute(j, "offline", False, [])))
            j.close()
            self.assertEqual(calls, 2523)
            self.assertEqual(archive(folder)["operations"]["accepted_primary"], 2520)
            with self.assertRaisesRegex(ValueError, "Offline fixture"):
                read_run(folder)

    def test_neutral_model_mismatch_never_admits_primary(self):
        pre, _ = slots()
        calls = []
        original = httpx.AsyncClient

        def handler(req):
            calls.append(req.content)
            self.assertTrue(any(req.content == b for r, b in pre))
            return httpx.Response(
                200, stream=Stream(response(pre[0][0], "OK", model="unregistered-alias"))
            )

        with (
            tempfile.TemporaryDirectory() as name,
            redirect_stdout(io.StringIO()),
            patch(
                "gbc.runtime.httpx.AsyncClient",
                lambda **opts: original(transport=httpx.MockTransport(handler)),
            ),
        ):
            m = manifest()
            j = Journal(Path(name), m, manifest_limits(m))
            self.assertEqual(asyncio.run(execute(j, "offline", False, [])), "model_identifier")
            self.assertEqual(len(calls), 1)
            j.close()

    def test_registration_accepts_exact_html_link_or_labelled_sha(self):
        m = manifest()
        record = {"id": 1234, "doi": m["doi"], "state": "done", "submitted": True}
        for content in (f'<a href="{RELEASE}">protocol</a>', f"Archive SHA-256: {m['archive_sha256']}"):
            validate_registration(m, record | {"metadata": {"description": content}})
        for content in (RELEASE + "-other", "SHA-256: " + "c" * 64):
            with self.assertRaises(ValueError):
                validate_registration(m, record | {"metadata": {"description": content}})
