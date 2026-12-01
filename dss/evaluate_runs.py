# evaluate_runs.py
#
# Scores one or more run folders with identical counting rules.
#
# Decision level (rain verification on the sowing day)
#   issued          every "prepare to sow" SMS (initial + re-analysis alerts)
#   sown            alerts whose observed rain met the rule -> farmer told to sow
#   no_sow          alerts whose observed rain did NOT meet the rule ("do not sow")
#   superseded      alerts that fell due while a crop was already growing
#   pending         alerts still awaiting verification when the period ended
#
# Crop level (APSIM outcome of every sowing)
#   good_harvest    reached maturity with yield >= MIN_T_HA (default 1.0 t/ha)
#   poor_harvest    reached maturity with yield <  MIN_T_HA
#   crop_failed     APSIM crop failure (e.g. no emergence: sown into dry soil)
#   growing         still in the field when the period ended (not scored)
#
# Summary rates
#   decision_rate   sown / (sown + no_sow)
#   crop_rate       good_harvest / (sowings with a known outcome)
#   overall_rate    good_harvest / (issued - alerts whose sowing is still growing)
#                   = share of recommendations that ended in a good harvest
#
# usage: python evaluate_runs.py RUN_DIR [RUN_DIR ...]

import os
import sqlite3
import sys

MIN_T_HA = float(os.environ.get('MIN_HARVEST_T_HA', '1.0'))


def score(run_dir):
    t = sqlite3.connect(f"file:{os.path.join(run_dir, 'databases', 'triggers.db')}?mode=ro", uri=True)
    rows = t.execute("""SELECT id, parent_alert_id, status, verification_passed, trigger_type, actual_sowing_date
                        FROM sowing_alerts ORDER BY id""").fetchall()
    state = t.execute("SELECT [current_date] FROM simulation_state WHERE id = 1").fetchone()
    strategy = t.execute("SELECT strategy FROM sowing_alerts WHERE strategy IS NOT NULL LIMIT 1").fetchone()

    pending = [r for r in rows if r[2] in ('detected', 'prepared', 'amended')]
    superseded = [r for r in rows if r[2] == 'superseded']
    sown = [r for r in rows if r[3] == 1]
    no_sow = [r for r in rows if r[2] == 'failed']
    issued = len(rows) - len(pending)

    harvest_yield, failed = {}, {}
    apsim_db = os.path.join(run_dir, 'databases', 'apsim_outputs.db')
    if os.path.exists(apsim_db):
        a = sqlite3.connect(f"file:{apsim_db}?mode=ro", uri=True)
        for alert_id, grain in a.execute("SELECT alert_id, final_grain_weight FROM crop_harvests"):
            harvest_yield[alert_id] = (grain or 0) * 10 / 1000  # g/m2 -> t/ha
        for alert_id, reason in a.execute("SELECT alert_id, failure_reason FROM crop_failures"):
            failed[alert_id] = reason

    good = [r for r in sown if harvest_yield.get(r[0], -1) >= MIN_T_HA]
    poor = [r for r in sown if r[0] in harvest_yield and harvest_yield[r[0]] < MIN_T_HA]
    crop_failed = [r for r in sown if r[0] in failed and r[0] not in harvest_yield]
    growing = [r for r in sown if r[0] not in harvest_yield and r[0] not in failed]
    known = len(good) + len(poor) + len(crop_failed)

    def pct(n, d):
        return 100.0 * n / d if d else float('nan')

    yields = [harvest_yield[r[0]] for r in sown if r[0] in harvest_yield]
    return {
        'run': os.path.basename(os.path.normpath(run_dir)),
        'strategy': strategy[0] if strategy else '?',
        'last_day': state[0] if state else '?',
        'issued': issued,
        'sown': len(sown),
        'no_sow': len(no_sow),
        'superseded': len(superseded),
        'pending': len(pending),
        'good_harvest': len(good),
        'poor_harvest': len(poor),
        'crop_failed': len(crop_failed),
        'growing': len(growing),
        'decision_rate': pct(len(sown), len(sown) + len(no_sow)),
        'crop_rate': pct(len(good), known),
        'overall_rate': pct(len(good), issued - len(growing)),
        'mean_yield_t_ha': (sum(yields) / len(yields)) if yields else float('nan'),
        'detail': [(r[0], r[5], r[4],
                    f"{harvest_yield[r[0]]:.2f} t/ha" if r[0] in harvest_yield
                    else (f"FAILED: {failed[r[0]]}" if r[0] in failed else 'growing'))
                   for r in sown],
    }


def main(dirs):
    cols = ['run', 'strategy', 'last_day', 'issued', 'sown', 'no_sow', 'superseded', 'pending',
            'good_harvest', 'poor_harvest', 'crop_failed', 'growing',
            'decision_rate', 'crop_rate', 'overall_rate', 'mean_yield_t_ha']
    results = [score(d) for d in dirs]
    print('\t'.join(cols))
    for r in results:
        print('\t'.join(f"{r[c]:.1f}" if isinstance(r[c], float) else str(r[c]) for c in cols))
    for r in results:
        print(f"\n{r['run']} sowings:")
        for alert_id, sow_date, pattern, outcome in r['detail']:
            print(f"  alert {alert_id:>3}  sown {sow_date}  {pattern:<15} {outcome}")


if __name__ == '__main__':
    main(sys.argv[1:] or ['.'])
