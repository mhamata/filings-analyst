"""Probe CPython's list.sort(key=..., reverse=True) on float keys, including
NaN, the way analytics.largest_movers sorts (`key=abs(value)`).

With NaN keys the result depends on timsort's exact comparison sequence,
which changed in CPython 3.13 (count_run). Run under each interpreter:

    <python> rust/fa-core/tests/data/gen_sort_probe.py rust/fa-core/tests/data/py_sort_probe_<ver>.json
"""
import json
import math
import random
import sys

rng = random.Random(20261014)
pool = [0.0, -0.0, 1.0, -1.0, 2.0, 0.5, -0.5, 3.0, math.inf, -math.inf, math.nan, 0.1, -2.0, 7.25]
cases = []
for index in range(1500):
    n = rng.randint(0, 30) if index % 10 else rng.randint(40, 63)
    mode = index % 3
    if mode == 0:
        values = [rng.choice(pool) for _ in range(n)]
    elif mode == 1:
        values = [rng.choice(pool[:8]) if rng.random() < 0.7 else rng.uniform(-5, 5) for _ in range(n)]
        for _ in range(rng.randint(0, 3)):
            if values:
                values[rng.randrange(n)] = math.nan
    else:
        values = [round(rng.uniform(-3, 3), 1) for _ in range(n)]
        if values and rng.random() < 0.8:
            values[rng.randrange(n)] = math.nan
    order = list(range(n))
    order.sort(key=lambda i: abs(values[i]), reverse=True)
    cases.append({"values": [v if math.isfinite(v) else repr(v) for v in values], "order": order})
json.dump({"python": sys.version.split()[0], "cases": cases}, open(sys.argv[1], "w"), separators=(",", ":"))
print(sys.version.split()[0], len(cases))
