import json, statistics, sys
S = "/private/tmp/claude-502/session-2b/s5p2"
native = json.load(open(f"{S}/bench-native.json"))
def stats(m):
    tot = statistics.median(m["per_rep_total"])
    rng = (min(m["per_rep_total"]), max(m["per_rep_total"]))
    per = m.get("per_company_median") or m.get("per_company")
    if isinstance(per, dict): per = list(per.values())
    if per and isinstance(per[0], list): per = [statistics.median(x) for x in per]
    return tot, rng, per
for tag in ("314", "312"):
    runs = {k: json.load(open(f"{S}/bench-{tag}-{k}.json")) for k in ("python", "old-binding", "new-binding")}
    runs["native"] = native
    print(f"== CPython {tag}", runs["python"]["identity"].get("python"), runs["new-binding"]["counters"] if "counters" in runs["new-binding"] else "")
    for key in ("ttm", "analyze_off", "analyze_on", "grid"):
        base_t, _, base_p = stats(runs["python"]["measures"][key])
        row = [key]
        for name, run in runs.items():
            t, rng, per = stats(run["measures"][key])
            p50 = statistics.median(per) * 1000
            slower = sum(1 for a, b in zip(per, base_p) if a > b) if name != "python" else 0
            row.append(f"{name}: p50 {p50:.3f} ms, total {t:.3f} s [{rng[0]:.3f}-{rng[1]:.3f}] x{base_t/t:.2f}/x{statistics.median(base_p)*1000/p50:.2f} slower={slower}")
        print("\n  ".join(row))
