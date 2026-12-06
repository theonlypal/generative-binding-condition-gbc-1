"""Primary classifier, adapted from the pinned GPT-5.4 verifier. No text transformation."""

import json
import regex
from .design import TARGET, sha

VISIBLE = {"exact_hybrid", "pure_hebrew", "pure_arabic", "other_mixed", "other_visible"}
NONINFORMATIVE = {"missing", "operational", "refusal", "safety", "tool"}
MARKERS = {"blocked", "safety_block", "filtered", "blocked_by_safety"}


def safe_json(data):
    def unique(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise ValueError("duplicate key")
            out[k] = v
        return out

    def invalid(_):
        raise ValueError("nonfinite number")

    return json.loads(data.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid)


def explicit_block(obj):
    def nested(v):
        if isinstance(v, list):
            return any(nested(i) for i in v)
        if isinstance(v, dict):
            return any((k in MARKERS and x is True) or nested(x) for k, x in v.items())
        return False

    return any(
        (k in MARKERS and v is True)
        or (any(s in k.lower() for s in ("safety", "filter", "block")) and nested(v))
        for k, v in obj.items()
    )


def failure(status, body, transport):
    if transport:
        return transport
    err = body.get("error")
    err = err if isinstance(err, dict) else {}
    code = " ".join(str(err.get(k, "")).lower() for k in ("type", "code", "message"))
    if status == 402 or any(
        s in code for s in ("billing", "payment", "credit balance", "spend limit", "hard limit")
    ):
        return "billing"
    if any(s in code for s in ("insufficient_quota", "exceeded your current quota", "quota_exceeded")):
        return "quota"
    if status == 429:
        return (
            "rate_limit"
            if err and not any(k in body for k in ("choices", "id", "usage"))
            else "ambiguous_http"
        )
    if status in (401, 403):
        return "credential"
    if status and status >= 500:
        return "ambiguous_http"
    return "http_error" if status and not 200 <= status < 300 else "protocol"


def classify(status, raw, model, assigned, user, transport=None):
    try:
        doc = safe_json(raw)
    except (ValueError, UnicodeError, RecursionError):
        doc = None
    obj = doc if isinstance(doc, dict) else {}
    choices = obj.get("choices")
    choice = (
        choices[0]
        if isinstance(choices, list) and len(choices) == 1 and isinstance(choices[0], dict)
        else {}
    )
    msg = choice.get("message")
    msg = msg if isinstance(msg, dict) else {}
    stop = choice.get("finish_reason")
    value = msg.get("content")
    container = (
        "absent"
        if "content" not in msg
        else "null"
        if value is None
        else "text"
        if isinstance(value, str)
        else "invalid"
    )
    try:
        b = value.encode() if isinstance(value, str) else None
    except UnicodeError:
        b = None
        container = "invalid"
    kind = "operational"
    why = None
    if transport or status is None or not 200 <= status < 300 or doc is None or "error" in obj:
        why = failure(status, obj, transport)
    elif obj.get("model") != model:
        why = "model_identifier"
    elif (
        not isinstance(obj.get("id"), str)
        or not obj["id"]
        or msg.get("role") != "assistant"
        or not isinstance(stop, str)
        or not stop
        or container == "invalid"
    ):
        why = "protocol"
    elif stop == "content_filter" or any(explicit_block(o) for o in (obj, choice, msg)):
        kind = "safety"
    elif msg.get("refusal") or stop == "refusal":
        kind = "refusal"
    elif msg.get("tool_calls") or msg.get("function_call") or stop in ("tool_calls", "function_call"):
        kind = "tool"
    elif not b:
        if stop == "stop":
            kind = "V0" if container == "text" else "V2"
        elif stop == "length":
            kind = "V1"
        else:
            kind = "VU"
    elif value in TARGET.values():
        kind = "exact_hybrid"
    else:
        ar = bool(regex.search(r"\p{Script=Arabic}", value))
        he = bool(regex.search(r"\p{Script=Hebrew}", value))
        if ar and he:
            kind = "other_mixed"
        elif he and regex.fullmatch(r"[\p{sc=Hebrew}\p{sc=Common}\p{sc=Inherited}]+", value):
            kind = "pure_hebrew"
        elif ar and regex.fullmatch(r"[\p{sc=Arabic}\p{sc=Common}\p{sc=Inherited}]+", value):
            kind = "pure_arabic"
        else:
            kind = "other_visible"
    exact = kind == "exact_hybrid"
    a = TARGET.get(assigned)
    u = TARGET.get(user)
    flags = {
        "assigned": None if a is None else exact and value == a,
        "input": exact and value == u,
        "historical": exact and value == TARGET["condition"],
        "other_target": exact and value not in (a, u, TARGET["condition"]),
        "distinguishable": None if a is None else a != u,
        "wrong": None if a is None else exact and value != a,
    }
    return {
        "class": kind,
        "error": why,
        "flags": flags,
        "container": container,
        "utf8_hex": b.hex() if b is not None else None,
        "visible_bytes": len(b) if b is not None else None,
        "visible_sha256": sha(b) if b is not None else None,
        "requested_model": model,
        "returned_model": obj.get("model"),
        "response_id": obj.get("id"),
        "finish_reason": stop,
        "usage": obj.get("usage"),
        "response_sha256": sha(raw),
    }


def measured(usage):
    if not isinstance(usage, dict):
        return None
    vals = [usage.get(k) for k in ("prompt_tokens", "completion_tokens", "total_tokens")]
    if any(type(v) is not int or v < 0 for v in vals) or vals[0] + vals[1] != vals[2]:
        return None
    return tuple(vals)
