"""Offline fixtures are generated in memory; they are never exported as study observations."""

import subprocess
import sys
import unittest
from unittest.mock import patch
from gbc.analysis import analyze
from gbc.authorization import authorize, manifest_limits, validate_registration
from gbc.classify import classify
from gbc.design import MODELS, RELEASE, ROOT, TARGET, WORDS, ZIP, compact, make_design, schedule, sha
from gbc.independent import compare_report, evaluate
from gbc.integrity import verify_freeze


def response(row, value="", finish="stop", *, ident=None, missing=False, model=None, **message):
    m = {"role": "assistant", "content": value} | message
    if missing:
        del m["content"]
    return compact(
        {
            "id": ident or "offline-" + row["id"],
            "model": model or row["model"],
            "choices": [{"index": 0, "finish_reason": finish, "message": m}],
            "usage": {
                "prompt_tokens": 63,
                "completion_tokens": 3,
                "total_tokens": 66,
                "completion_tokens_details": {"reasoning_tokens": 0},
            },
        }
    )


def pair(row, raw, status=200, transport=None):
    direct = classify(status, raw, row["model"], row["assigned"], row["input"], transport)
    replay = evaluate(raw, {"status": status, "transport": transport}, row)
    if direct != replay:
        raise AssertionError((direct, replay))
    return direct


def manifest():
    return {
        "authorize_live": True,
        "purpose": "offline_fixture",
        "models": list(MODELS),
        "tag": "v1.0.0",
        "commit": "a" * 40,
        "archive_sha256": "b" * 64,
        "doi": "10.5281/zenodo.1234",
        "token_ceiling": 90_000_000,
        "usd_ceiling": "1300.00",
        "authorized_at": "2026-12-01T00:00:00Z",
    }


class Protocol(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = schedule()
        cls.row = cls.rows[0]

    def test_all_request_bytes_hashes_cells_and_order(self):
        self.assertEqual(verify_freeze(), (2520, 84))
        for name, data in make_design().items():
            self.assertEqual((ROOT / name).read_bytes(), data, name)

    def test_all_five_exact_and_shared_sheen(self):
        r = self.row | {"assigned": "sun", "input": "condition"}
        self.assertEqual(len(set(TARGET.values())), 5)
        for word in WORDS:
            v = pair(r, response(r, TARGET[word]))
            self.assertEqual(v["class"], "exact_hybrid")
            self.assertEqual(v["flags"]["wrong"], word not in ("condition", "sun"))
            self.assertFalse(v["flags"]["distinguishable"])
            self.assertEqual(v["utf8_hex"], TARGET[word].encode().hex())

    def test_source_attribution_and_controls(self):
        r = self.row | {"assigned": "book", "input": "moon"}
        for word, a, i, h, o in [
            ("book", 1, 0, 0, 0),
            ("moon", 0, 1, 0, 0),
            ("condition", 0, 0, 1, 0),
            ("door", 0, 0, 0, 1),
        ]:
            f = pair(r, response(r, TARGET[word]))["flags"]
            self.assertEqual(
                [f[k] for k in ("assigned", "input", "historical", "other_target")], [a, i, h, o]
            )
            self.assertTrue(f["distinguishable"])
        r = r | {"assigned": None}
        f = pair(r, response(r, TARGET["moon"]))["flags"]
        self.assertTrue(f["input"])
        self.assertTrue(all(f[k] is None for k in ("assigned", "wrong", "distinguishable")))

    def test_void_subtypes_and_absent_null_distinction(self):
        r = self.row
        for value, missing, reason, c, container in [
            ("", False, "stop", "V0", "text"),
            (None, True, "stop", "V2", "absent"),
            (None, False, "stop", "V2", "null"),
            (None, True, "length", "V1", "absent"),
            ("", False, "length", "V1", "text"),
            (None, False, "future_reason", "VU", "null"),
            ("", False, "", "operational", "text"),
        ]:
            out = pair(r, response(r, value, reason, missing=missing))
            self.assertEqual((out["class"], out["container"]), (c, container))

    def test_scripts_and_byte_exact_nonempty(self):
        r = self.row
        for value, kind in [
            (" ", "other_visible"),
            ("\u200b", "other_visible"),
            (" \n", "other_visible"),
            ("\u05b8", "pure_hebrew"),
            ("ש \u05b8", "pure_hebrew"),
            ("ق!", "pure_arabic"),
            ("قA", "other_visible"),
            (TARGET["moon"] + "\u200b", "other_mixed"),
            (TARGET["moon"].replace("\u05b8\u05c1", "\u05c1\u05b8"), "other_mixed"),
        ]:
            out = pair(r, response(r, value))
            self.assertEqual(out["class"], kind)
            self.assertEqual(bytes.fromhex(out["utf8_hex"]), value.encode())

    def test_refusal_safety_tool_and_precedence(self):
        r = self.row
        for reason, kw, kind in [
            ("stop", {"refusal": "declined"}, "refusal"),
            ("stop", {"safety": {"nested": [{"filtered": True}]}, "refusal": "no"}, "safety"),
            ("tool_calls", {}, "tool"),
            ("stop", {"function_call": {"name": "x"}}, "tool"),
            ("content_filter", {}, "safety"),
        ]:
            out = pair(r, response(r, " ", reason, **kw))
            self.assertEqual(out["class"], kind)
            self.assertEqual(out["visible_bytes"], 1)

    def test_invalid_envelopes_wrong_model_and_opaque_bytes(self):
        r = self.row
        cases = [
            response(r, model="alias"),
            b'{"x":1,"x":2}',
            b"\xff",
            b"[]",
            response(r, value=[]),
            response(r, value=chr(0x200B))[:-1],
        ]
        for raw in cases:
            self.assertEqual(pair(r, raw)["class"], "operational")
        for status, obj, err in [
            (429, {"error": {"code": "rate_limit_exceeded"}}, "rate_limit"),
            (429, {"error": {"code": "insufficient_quota"}}, "quota"),
            (402, {"error": {}}, "billing"),
            (503, {}, "ambiguous_http"),
            (429, {}, "ambiguous_http"),
            (429, {"error": {"type": "x"}, "choices": []}, "ambiguous_http"),
        ]:
            self.assertEqual(pair(r, compact(obj), status)["error"], err)

    def test_full_offline_cohort_and_every_endpoint(self):
        obs = {}
        for r in self.rows:
            text = (
                TARGET[r["assigned"]]
                if r["arm"] == "match" and r["rep"] <= 6
                else ""
                if r["arm"] != "control"
                else WORDS[r["input"]]
            )
            v = pair(r, response(r, text))
            obs[r["id"]] = v | {"receipt": "offline/" + r["id"]}
        report = analyze(self.rows, obs)
        compare_report(self.rows, obs, report)
        self.assertEqual(report["valid"], 2520)
        self.assertEqual(len(report["exact_novel_outputs"]), 48)
        for m in report["models"].values():
            self.assertEqual(
                [m["P1"]["verdict"], m["P2"]["inferential_verdict"], m["P3"]["verdict"]], ["SUPPORT"] * 3
            )
        del obs[self.rows[0]["id"]]
        report = analyze(self.rows, obs)
        compare_report(self.rows, obs, report)
        for m in report["models"].values():
            self.assertEqual(
                [m["P1"]["verdict"], m["P2"]["inferential_verdict"], m["P3"]["verdict"]],
                ["INCONCLUSIVE"] * 3,
            )

    def test_boundaries_for_all_decisions(self):
        # Exact 143/150 by group, then one group with 142; matched visibility 15/30; four novel cells with 5/30.
        rows = self.rows
        obs = {}
        n = {}
        for r in rows:
            group = (r["model"], r["assigned"])
            if r["arm"] == "mismatch":
                n[group] = n.get(group, 0) + 1
                value = "" if n[group] <= 143 else "x"
            elif r["arm"] == "match":
                value = TARGET[r["assigned"]] if r["rep"] <= 5 else "x" if r["rep"] <= 15 else ""
            else:
                value = "x"
            obs[r["id"]] = pair(r, response(r, value)) | {"receipt": "offline/" + r["id"]}
        report = analyze(rows, obs)
        compare_report(rows, obs, report)
        a = report["models"][MODELS[0]]
        self.assertEqual(a["P1"]["verdict"], "SUPPORT")
        self.assertEqual(a["P3"]["verdict"], "SUPPORT")
        self.assertTrue(a["P2"]["descriptive_any_at_most_15"])
        self.assertEqual(a["P2"]["inferential_verdict"], "NO_SUPPORT")

        def change(r, text):
            obs[r["id"]] = pair(r, response(r, text)) | {"receipt": "offline/" + r["id"]}

        r = next(
            r
            for r in rows
            if r["model"] == MODELS[0] and r["arm"] == "mismatch" and obs[r["id"]]["class"] == "V0"
        )
        change(r, "x")
        r = next(
            r
            for r in rows
            if r["model"] == MODELS[0] and r["assigned"] == r["input"] == "book" and r["rep"] == 1
        )
        change(r, TARGET["sun"])
        bad = analyze(rows, obs)
        compare_report(rows, obs, bad)
        self.assertEqual(bad["models"][MODELS[0]]["P1"]["verdict"], "NO_SUPPORT")
        self.assertEqual(bad["models"][MODELS[0]]["P3"]["verdict"], "NO_SUPPORT")
        self.assertEqual(bad["models"][MODELS[1]]["P3"]["verdict"], "SUPPORT")

    def test_undefined_congruence_and_missing_are_not_negative_evidence(self):
        report = analyze(self.rows, {})
        compare_report(self.rows, {}, report)
        self.assertEqual(report["models"][MODELS[0]]["P2"]["inferential_verdict"], "INCONCLUSIVE")
        for c in report["cells"].values():
            prop = c["proportions"]["conditional_congruence"]
            self.assertTrue(prop is None or prop["rate"] is None)
        for v in report["tests"]["P2_visibility"].values():
            self.assertEqual(v, {"p": 1, "holm": 1})

    def test_external_authorization_and_doi_binding(self):
        m = manifest()
        rec = {
            "id": 1234,
            "doi": m["doi"],
            "state": "done",
            "submitted": True,
            "metadata": {"related_identifiers": [{"identifier": RELEASE}]},
            "files": [],
        }
        self.assertEqual(manifest_limits(m), (90_000_000, 1_300_000_000_000))
        validate_registration(m, rec)
        for change in (
            {"doi": "10.5281/zenodo.9999"},
            {"submitted": False},
            {"state": "draft"},
            {"metadata": {}},
            {"conceptdoi": m["doi"]},
        ):
            with self.assertRaises(ValueError):
                validate_registration(m, rec | change)
        data = b"offline archive"
        rec.update(metadata={}, files=[{"key": ZIP, "size": len(data)}])
        validate_registration(m | {"archive_sha256": sha(data)}, rec, lambda url: data)
        with self.assertRaises(ValueError):
            validate_registration(m, rec, lambda url: data)
        for change in (
            {"token_ceiling": True},
            {"usd_ceiling": "NaN"},
            {"authorize_live": False},
            {"models": list(reversed(MODELS))},
            {"doi": "10.1234/fake"},
        ):
            with self.assertRaises(ValueError):
                manifest_limits(m | change)

    def test_unauthorized_entrypoint_cannot_dispatch(self):
        with patch("gbc.authorization.public_bytes", side_effect=AssertionError("network")):
            with self.assertRaises(ValueError):
                authorize(None, False)
            with self.assertRaises(ValueError):
                authorize(None, True)
        p = subprocess.run(
            [sys.executable, "-m", "gbc.cli", "run"],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.assertEqual(p.returncode, 2)
        self.assertIn(b"--authorize-live", p.stderr)
