"""Search of ALL sowing triggers on the locked pipeline (AgERA5 + IMERG rain, APSIM landscape, GEFS-style forecasts).
Every rule is played through the DSS flow (forecast alert -> check on the sowing day on observed rain -> resume /
fallback) for 66 seasons (1991-2023) x 10 forecast realisations, and once with a perfect forecast (= observed rain).
Families:
  D  X mm on EACH of N days            N 1-3, X 5-30
  W  X mm in total over N days         N 2-5, X 10-80, optional >= 2/3 wet days (N >= 3)
  E  envelope LO-HI mm over N days     N 2-5, LO 10-70, HI LO+10..LO+80 (building block of the hybrid, used alone)
  H  hybrid design                     2-d + 3-d primary envelopes, 4-d + 5-d fallbacks (3 observed days + 1/2 forecast
                                       days), built from the 5 best envelopes per N found in family E, + published set
  W2 two windows (2 d OR 3 d)          from the 5 best 2-d and 3-d windows
  P  published DSS daily (reference)
Score of a rule = share of seasons with a GOOD sowing day (yield >= 90 % of the season best in the planting window
AND no 7-day dry spell (< 1 mm) in the 20 days after sowing). Eligible: no sowing by window end in <= 5 % of seasons.
"""
import itertools
import os
from datetime import date
from multiprocessing import Pool
import numpy as np, pandas as pd
import common as ev

land, rain_s = ev.load_landscape(), ev.load_rain()
OBS_S = rain_s.loc[:"2024-02-28"]
D0 = OBS_S.index[0].date()
OBS = OBS_S.to_numpy().astype(float)
assert len(OBS) == (OBS_S.index[-1].date() - D0).days + 1, "gaps in the rain record"
Z = np.load(ev.FC_NPZ)
F, ORD = Z["F"], Z["init_ordinal"]
R = F.shape[0]
NDAY = len(OBS)
day = lambda d: (d - D0).days
# FC[r, i, k] = forecast issued on the morning of day i for day i+k  (npz: issued on d -> F[r, index(d-1), k])
FC = np.full((R, NDAY, 5), np.nan, np.float32)
for j, o in enumerate(ORD):                    # F index j = issued on the morning of init j + 1 day
    i = day(date.fromordinal(int(o))) + 1
    if 0 <= i < NDAY:
        FC[:, i, :] = F[:, j, :]
Y = np.full(NDAY, np.nan)
for d, v in land["yield_t"].items():
    i = day(d.date())
    if 0 <= i < NDAY:
        Y[i] = v
FS = np.zeros(NDAY, bool)
for i in range(NDAY - 20):
    run_ = b = 0
    for x in OBS[i:i + 20]:
        run_ = run_ + 1 if x < 1 else 0
        b = max(b, run_)
    FS[i] = b >= 7
SEAS = []
for y in ev.TRAIN:
    for s, (a, e) in (("LR", ((3, 15), (5, 31))), ("SR", ((9, 15), (11, 30)))):
        i0, i1 = day(date(y, *a)), day(date(y, *e))
        SEAS.append((s, y, i0, i1, np.nanmax(Y[i0:i1 + 1])))
YEARS = np.array([x[1] for x in SEAS])


def ok(rule, v):
    t, nn, a, b, w = rule
    if t == "D":
        return all(x >= a for x in v)
    s = sum(v)
    return s >= a and (b is None or s <= b) and (w == 0 or sum(x >= 1 for x in v) >= w)


def vals(r, d, ws, nn):
    """observed before day d, forecast issued on d from d on; r = -1: perfect forecast"""
    out = []
    for j in range(nn):
        i = ws + j
        if i < d or r < 0:
            out.append(OBS[i])
        else:
            v = FC[r, d, i - d]
            if np.isnan(v):
                return None
            out.append(float(v))
    return out


def scan(rules, r, d, look, past):
    """first trigger: past=True windows may end d..d+4 with observed past days (custom rules);
    past=False fully forecast windows inside `look` days (DSS hybrid primary, DSS daily)"""
    t = None
    for rule in rules:
        nn = rule[1]
        if not past and nn > look:
            continue
        offs = range(5) if past else range(0, look - nn + 1)
        for off in offs:
            ws = d + off - nn + 1 if past else d + off
            v = vals(r, d, ws, nn)
            if v is None:
                if past:
                    continue
                break
            if ok(rule, v):
                c = (ws + nn, ws, rule)
                if t is None or (c[0], nn) < (t[0], t[2][1]):
                    t = c
                break
    return t


def play(kind, spec, r, i0, i1):
    d, alerts, canc = i0, 0, 0
    while d <= i1:
        if kind == "C":
            t = scan(spec, r, d, 5, True)
        elif kind == "H":
            t = scan(spec["p"], r, d, 5, False)
        else:
            t = scan(spec, r, d, 3, False)
        if t is None or t[0] > i1:
            d += 1
            continue
        t = t + ("p",)
        first_ws, first_sow = t[1], t[0]
        while t is not None:
            alerts += 1
            sow, ws, rule, stage = t
            if ok(rule, list(OBS[ws:ws + rule[1]])):
                return sow, alerts, canc, False
            canc += 1
            V, t = sow, None
            if kind == "H" and stage in ("p", "f4"):
                for nm, rule2, fd in (("f4", spec["f"][0], 1), ("f5", spec["f"][1], 2)):
                    if stage == "f4" and nm == "f4":
                        continue
                    fv = [OBS[V + j] if r < 0 else FC[r, V, j] for j in range(fd)]
                    if any(np.isnan(x) for x in fv):
                        continue
                    if ok(rule2, list(OBS[V - 3:V]) + [float(x) for x in fv]):
                        t = (V + fd, V - 3, rule2, nm)
                        if t[0] > i1:
                            t = None
                        break
            elif kind == "P" and V <= first_ws + 5:
                c = scan(spec, r, V, 3, False)
                if c is not None and abs(c[0] - first_sow) >= 2 and c[0] <= i1:
                    t = c + ("d",)
            if t is None:
                d = V
    return i1, alerts, canc, True


def evaluate_rule(job):
    name, fam, kind, spec = job
    res = {}
    for r in list(range(R)) + [-1]:
        rows = []
        for s, y, i0, i1, best in SEAS:
            sow, a, c, forced = play(kind, spec, r, i0, i1)
            rows.append((Y[sow] >= 0.9 * best and not FS[sow], Y[sow], FS[sow], forced, a, c))
        res[r] = np.array(rows, float).T
    return name, fam, np.mean([res[r] for r in range(R)], axis=0), res[-1]


def W(nn, x, hi=None, w=0):
    return ("W", nn, float(x), None if hi is None else float(hi), w)


def Dd(nn, x):
    return ("D", nn, float(x), None, 0)


def lab(rule):
    t, nn, a, b, w = rule
    if t == "D":
        return f"{a:g} mm on each of {nn} d"
    if b is None:
        return f"{a:g} mm in {nn} d" + (f" ({w}+ wet d)" if w else "")
    return f"{a:g}-{b:g} mm in {nn} d"


def summ(M, sel=None):
    sel = np.ones(M.shape[1], bool) if sel is None else sel
    g, yl, fs, fo, al, ca = (M[k][sel] for k in range(6))
    return {"good_pct": 100 * g.mean(), "yield": yl.mean(), "false_start_pct": 100 * fs.mean(),
            "no_sow_pct": 100 * fo.mean(), "alerts": al.mean(), "cancel_pct": 100 * ca.sum() / max(al.sum(), 1e-9)}


def run(jobs):
    with Pool(max(1, (os.cpu_count() or 2) - 2)) as p:
        return p.map(evaluate_rule, jobs, chunksize=2)


if __name__ == "__main__":
    jobs = [(lab(Dd(nn, x)), "D daily", "C", [Dd(nn, x)]) for nn, x in itertools.product((1, 2, 3), range(5, 31))]
    for nn, x in itertools.product((2, 3, 4, 5), range(10, 82, 2)):
        for w in ((0, 2, 3) if nn >= 3 else (0,)):
            jobs.append((lab(W(nn, x, None, w)), "W window", "C", [W(nn, x, None, w)]))
    for nn, lo in itertools.product((2, 3, 4, 5), range(10, 75, 5)):
        for hi in range(lo + 10, lo + 90, 10):
            jobs.append((lab(W(nn, lo, hi)), "E envelope", "C", [W(nn, lo, hi)]))
    jobs.append(("published DSS daily 18x2 / 10x3", "P published", "P", [Dd(2, 18), Dd(3, 10), Dd(5, 5)]))
    print(len(jobs), "rules in families D, W, E, P", flush=True)
    out = run(jobs)
    SPEC = {j[0]: j[3] for j in jobs}
    top = {}
    for nn in (2, 3, 4, 5):
        c = [(summ(M)["good_pct"], name) for name, f, M, _ in out
             if f == "E envelope" and SPEC[name][0][1] == nn and summ(M)["no_sow_pct"] <= 20]
        top[nn] = [x[1] for x in sorted(c, reverse=True)[:5]]
    print("best envelopes per N:", top, flush=True)
    hj = []
    for p2, p3, f4, f5 in itertools.product(top[2], top[3], top[4][:3], top[5][:3]):
        hj.append((f"hybrid {p2} / {p3} | fallback {f4} / {f5}", "H hybrid", "H",
                   {"p": [SPEC[p2][0], SPEC[p3][0]], "f": [SPEC[f4][0], SPEC[f5][0]]}))
    hj.append(("hybrid PUBLISHED 32-34 mm in 2 d / 30-45 mm in 3 d | fallback 40-52 / 25-35", "H hybrid", "H",
               {"p": [W(2, 32, 34), W(3, 30, 45)], "f": [W(4, 40, 52), W(5, 25, 35)]}))
    Wb = sorted([(summ(M)["good_pct"], name) for name, f, M, _ in out
                 if f == "W window" and summ(M)["no_sow_pct"] <= 5 and "wet" not in name], reverse=True)
    w2 = [nm for _, nm in Wb if SPEC[nm][0][1] == 2][:5]
    w3 = [nm for _, nm in Wb if SPEC[nm][0][1] == 3][:5]
    for a, b in itertools.product(w2, w3):
        hj.append((f"{a} OR {b}", "W2 two-window", "C", [SPEC[a][0], SPEC[b][0]]))
    print(len(hj), "hybrid and two-window rules", flush=True)
    out += run(hj)
    rows = []
    for name, f, M, Mp in out:
        a, b = summ(M), summ(Mp)
        rows.append({"rule": name, "family": f, **{k: round(v, 2) for k, v in a.items()},
                     "perfect_good_pct": round(b["good_pct"], 1), "perfect_false_start_pct": round(b["false_start_pct"], 1),
                     "perfect_no_sow_pct": round(b["no_sow_pct"], 1)})
    pd.DataFrame(rows).to_csv(f"{ev.RESULTS}/search_all.csv", index=False)
    np.savez_compressed(f"{ev.RESULTS}/search_all_seasons.npz", names=np.array([o[0] for o in out]),
                        fams=np.array([o[1] for o in out]), M=np.stack([o[2] for o in out]), years=YEARS)
    print("done", len(rows), flush=True)
