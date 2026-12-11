"""Ranking and leave-one-year-out cross-validation of the full trigger search (search_all.py output)."""
import numpy as np, pandas as pd
import os
import common
RES = common.RESULTS
T = pd.read_csv(f"{RES}/search_all.csv")
Z = np.load(f"{RES}/search_all_seasons.npz")
names, fams, M, years = list(Z["names"]), list(Z["fams"]), Z["M"], Z["years"]
idx = {n: i for i, n in enumerate(names)}
EXTRA = {"35 mm in 3 d": [("W", 3, 35.0, None, 0)]}          # locked rules not on the 2-mm grid
missing = [n for n in EXTRA if n not in idx]
if missing:
    import search_all as sa
    for n in missing:
        _, _, Mx, Mp = sa.evaluate_rule((n, "W window", "C", EXTRA[n]))
        a, b = sa.summ(Mx), sa.summ(Mp)
        T = pd.concat([T, pd.DataFrame([{"rule": n, "family": "W window", **{k: round(v, 2) for k, v in a.items()},
                       "perfect_good_pct": round(b["good_pct"], 1), "perfect_false_start_pct": round(b["false_start_pct"], 1),
                       "perfect_no_sow_pct": round(b["no_sow_pct"], 1)}])], ignore_index=True)
        M = np.concatenate([M, Mx[None]]); names.append(n); fams.append("W window"); idx[n] = len(names) - 1
    T.to_csv(f"{RES}/search_all.csv", index=False)
MAX_NOSOW = float(os.environ.get("MAX_NOSOW", 5))
pd.set_option("display.width", 250); pd.set_option("display.max_colwidth", 90)
cols = ["rule", "good_pct", "yield", "false_start_pct", "no_sow_pct", "alerts", "cancel_pct",
        "perfect_good_pct", "perfect_false_start_pct", "perfect_no_sow_pct"]


def score(i, sel):
    g, yl, fs, fo = M[i, 0, sel], M[i, 1, sel], M[i, 2, sel], M[i, 3, sel]
    return (100 * fo.mean() <= MAX_NOSOW, g.mean(), yl.mean())


print(f"eligible = no sowing by window end in <= {MAX_NOSOW:g} % of seasons; ranked by good sowing %\n")
for fam in ["D daily", "W window", "E envelope", "W2 two-window", "H hybrid", "P published"]:
    sub = T[T.family == fam]
    el = sub[sub.no_sow_pct <= MAX_NOSOW].sort_values(["good_pct", "yield"], ascending=False)
    print(f"== {fam}: {len(sub)} rules, {len(el)} eligible; top 5 eligible")
    print((el if len(el) else sub.sort_values("good_pct", ascending=False)).head(5)[cols].to_string(index=False))
    print()
named = ["35 mm in 3 d", "18 mm in 2 d", "10 mm on each of 2 d", "20 mm in 3 d", "18 mm on each of 2 d",
         "published DSS daily 18x2 / 10x3", "hybrid PUBLISHED 32-34 mm in 2 d / 30-45 mm in 3 d | fallback 40-52 / 25-35"]
print("== locked triggers in the same search")
print(T.set_index("rule").loc[named].reset_index()[cols].to_string(index=False))

# leave-one-year-out: pick the best eligible rule on 32 years, play it in the held-out year
def cv(pool):
    out = np.zeros((4, len(years))); picks = []
    for y in np.unique(years):
        tr, te = years != y, years == y
        best = max(pool, key=lambda i: score(i, tr))
        picks.append(names[best])
        out[:, te] = M[best, :4][:, te]
    return out, pd.Series(picks).value_counts()

print("\n== leave-one-year-out: honest score of 'search, then use the best rule'")
rows = []
groups = {"all families": range(len(names))}
for fam in ["D daily", "W window", "E envelope", "W2 two-window", "H hybrid"]:
    groups[fam] = [i for i, f in enumerate(fams) if f == fam]
for gname, pool in groups.items():
    pool = list(pool)
    o, picks = cv(pool)
    rows.append({"search over": gname, "good_pct": round(100 * o[0].mean(), 1), "yield": round(o[1].mean(), 2),
                 "false_start_pct": round(100 * o[2].mean(), 1), "no_sow_pct": round(100 * o[3].mean(), 1),
                 "picked (folds)": "; ".join(f"{k} ({v})" for k, v in picks.head(3).items())})
print(pd.DataFrame(rows).to_string(index=False))
print("\n== fixed rules (no search, so no cross-validation needed)")
for n in named:
    i = idx[n]
    print(f"   {n:80s} good {100*M[i,0].mean():5.1f}  yield {M[i,1].mean():.2f}  FS {100*M[i,2].mean():4.1f}  no-sow {100*M[i,3].mean():4.1f}")
