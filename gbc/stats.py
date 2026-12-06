"""Exact rational tail tests; Wilson intervals are unadjusted, two-sided 95%."""

from fractions import Fraction
from math import comb, sqrt


def binom(k, n, side):
    if not n:
        return 1.0
    rng = range(k + 1) if side == "less" else range(k, n + 1)
    return float(Fraction(sum(comb(n, i) for i in rng), 2**n))


def fisher(a, n, b, m):
    hits = a + b
    weight = lambda i: comb(n, i) * comb(m, hits - i)
    obs = weight(a)
    return float(
        Fraction(
            sum(w for i in range(max(0, hits - m), min(n, hits) + 1) if (w := weight(i)) <= obs),
            comb(n + m, hits),
        )
    )


def holm(values):
    out = {}
    floor = 0
    for i, (k, p) in enumerate(sorted(values.items(), key=lambda x: (x[1], x[0]))):
        floor = max(floor, min(1, (len(values) - i) * p))
        out[k] = floor
    return out


def proportion(k, n):
    if not n:
        return {"k": k, "n": n, "rate": None, "wilson95": None}
    z = 1.959963984540054
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    half = z * sqrt((p * (1 - p) + z * z / (4 * n)) / n) / d
    return {"k": k, "n": n, "rate": p, "wilson95": [max(0, c - half), min(1, c + half)]}
