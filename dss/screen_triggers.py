# screen_triggers.py
#
# Fast screening of trigger settings WITHOUT APSIM.  Uses the real TriggerEngine
# and the same one-active-alert decision flow as decision_engine.py, but assumes
# the field is occupied for CROP_DAYS after each sowing instead of simulating the
# crop.  Use it to compare settings quickly; confirm with full runs (main.py --batch).
#
# usage: TRIGGER_STRATEGY=hybrid FORECAST_BIAS=rolling:60 python screen_triggers.py

import logging
import os
import sys
from datetime import datetime, timedelta

os.environ.setdefault('SOWING_BASE_DIR', os.path.join(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402
from config import SIMULATION_CONFIG, WEATHER_PATHS  # noqa: E402
from trigger_engine import TriggerEngine  # noqa: E402

logging.getLogger().setLevel(logging.WARNING)
CROP_DAYS = int(os.environ.get('CROP_DAYS', '102'))


def run():
    te = TriggerEngine(WEATHER_PATHS['actual'], WEATHER_PATHS['forecast'])
    day = datetime.strptime(SIMULATION_CONFIG['start_date'], '%Y-%m-%d')
    end = datetime.strptime(SIMULATION_CONFIG['end_date'], '%Y-%m-%d')
    field_free = day
    pending = None          # (alert dict, root id)
    alerts = []             # dicts with year, stage, outcome, root
    while day <= end:
        # 1. new triggers (only if field free and nothing pending)
        if pending is None and day >= field_free:
            triggers = te.detect_initial_triggers(day)
            if triggers:
                t = triggers[0]
                rec = {'id': len(alerts) + 1, 'issued': day, 'trigger': t, 'outcome': None}
                rec['root'] = rec['id']
                alerts.append(rec)
                pending = rec
        # 2. verification on the sowing day
        if pending is not None and pending['trigger']['sowing_date'].date() == day.date():
            rec = pending
            pending = None
            if te.verify_trigger_conditions(rec['trigger'], day):
                rec['outcome'] = 'sown'
                field_free = day + timedelta(days=CROP_DAYS)
            else:
                rec['outcome'] = 'false_alarm'
                failed = {'pattern_name': rec['trigger']['pattern_name'],
                          'start_date': rec['issued'], 'sowing_date': rec['trigger']['sowing_date']}
                nt = te.reanalyze_after_failure(failed, day)
                if nt:
                    new = {'id': len(alerts) + 1, 'issued': day, 'trigger': nt, 'outcome': None,
                           'root': rec['root']}
                    alerts.append(new)
                    pending = new
        day += timedelta(days=1)
    return alerts


def summarise(alerts, label):
    done = [a for a in alerts if a['outcome']]
    sown = sum(a['outcome'] == 'sown' for a in done)
    fa = sum(a['outcome'] == 'false_alarm' for a in done)
    roots = {}
    for a in done:
        roots.setdefault(a['root'], []).append(a)
    ep_ok = sum(any(x['outcome'] == 'sown' for x in v) for v in roots.values())
    primary_sown = sum(a['outcome'] == 'sown' and a['trigger']['stage'] in ('primary', 'daily') for a in done)
    rate = 100.0 * sown / (sown + fa) if sown + fa else float('nan')
    return (f"{label}\tissued={len(done)}\tsown={sown}\tfalse_alarms={fa}\trate={rate:.1f}%"
            f"\tepisodes={len(roots)}\tep_sown={ep_ok}\tsown_by_first_alert={primary_sown}")


if __name__ == '__main__':
    alerts = run()
    tag = f"{SIMULATION_CONFIG['trigger_strategy']}/{SIMULATION_CONFIG['forecast_bias']}"
    print(summarise(alerts, f"{tag}\tALL"))
    for year in sorted({a['trigger']['sowing_date'].year for a in alerts}):
        print(summarise([a for a in alerts if a['trigger']['sowing_date'].year == year], f"{tag}\t{year}"))
    if '-v' in sys.argv:
        for a in alerts:
            t = a['trigger']
            print(a['id'], a['root'], a['issued'].date(), t['pattern_name'], t['stage'], t['rain_amount'],
                  t['sowing_date'].date(), a['outcome'])
