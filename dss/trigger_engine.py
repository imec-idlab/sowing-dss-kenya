# trigger_engine.py
#
# Two sowing-trigger strategies share one interface so they can be compared on
# identical weather data:
#
#   hybrid  (paper method, AfricaTEK 2026 slides 7-8)
#     Phase A  scan the forecast for a cumulative-rain envelope over 2 or 3 days
#              (primary envelopes); sowing date = day after the rain window; verified
#              on that day against OBSERVED rain over the same window and envelope.
#     Phase B  if verification fails on day D, re-analyse with observed + forecast rain:
#                4-day envelope = observed D-3..D-1 + forecast D        -> sow D+1
#                5-day envelope = observed D-3..D-1 + forecast D..D+1   -> sow D+2
#              a failed 4-day fallback may still try the 5-day fallback; a failed
#              5-day fallback ends the chain (normal scanning resumes).
#     Envelope values (mm), chosen with HYBRID_ENVELOPES (see HYBRID_ENVELOPE_SETS):
#                                 2 days   3 days   4 days   5 days
#       recalibrated (default)    30-50    25-45    35-55    45-55
#       published                 32-34    30-45    40-52    25-35
#     'recalibrated': December 2026 search of 1,107 triggers on AgERA5 rain with the
#     IMERG drizzle correction, GEFS-based forecasts and APSIM maize, 1991-2023
#     (66 seasons x 10 forecast realisations, leave-one-year-out). The 2 mm wide
#     published 2-day envelope left about 1 season in 10 without a sowing alert;
#     the 20 mm wide envelopes keep the share of good sowing days and almost always
#     give an alert. 'published' reproduces the AfricaTEK 2026 runs and decision logs.
#
#   daily   (paper baseline, single-day threshold rule from iteration 4 backup)
#     every day in the window must reach the threshold:
#                18 mm/day for 2 days, 10 mm/day for 3 days (5 mm/day for 5 days
#                does not fit in the 3-day forecast window, as in the original)
#     verified with the same rule on observed rain; after a failure the forecast
#     is re-scanned for up to 5 days after the original detection.
#
# Optional forecast bias correction (FORECAST_BIAS, applies to both strategies):
#   none          use the forecast as issued (default)
#   static:K      multiply forecast rain by K
#   rolling:N     multiply by observed/forecast rain over the N days before the
#                 decision day (uses only past data, as it would in operation)

import logging
from datetime import datetime, date, timedelta

import pandas as pd

from config import SIMULATION_CONFIG

logger = logging.getLogger(__name__)

HYBRID_ENVELOPE_SETS = {            # days: (min_mm, max_mm)
    'recalibrated': {2: (30.0, 50.0), 3: (25.0, 45.0), 4: (35.0, 55.0), 5: (45.0, 55.0)},
    'published': {2: (32.0, 34.0), 3: (30.0, 45.0), 4: (40.0, 52.0), 5: (25.0, 35.0)},
}


def hybrid_envelopes(spec):
    """(primary, fallback) envelope tables from a set name in HYBRID_ENVELOPE_SETS or an explicit
    spec '2:LO-HI,3:LO-HI,4:LO-HI,5:LO-HI' (mm)."""
    spec = (spec or 'recalibrated').strip()
    if spec in HYBRID_ENVELOPE_SETS:
        env = HYBRID_ENVELOPE_SETS[spec]
    else:
        try:
            env = {int(k): tuple(float(x) for x in v.split('-'))
                   for k, v in (part.split(':') for part in spec.split(','))}
        except ValueError:
            raise ValueError(f"HYBRID_ENVELOPES '{spec}': use one of {sorted(HYBRID_ENVELOPE_SETS)} "
                             f"or '2:LO-HI,3:LO-HI,4:LO-HI,5:LO-HI'")
        if sorted(env) != [2, 3, 4, 5] or any(lo > hi for lo, hi in env.values()):
            raise ValueError(f"HYBRID_ENVELOPES '{spec}' needs a LO-HI range for 2, 3, 4 and 5 days")
    name = lambda n: f"{env[n][0]:g}-{env[n][1]:g}mm_{n}days"
    primary = {name(n): {'min_mm': env[n][0], 'max_mm': env[n][1], 'days': n} for n in (2, 3)}
    fallback = {name(n): {'min_mm': env[n][0], 'max_mm': env[n][1], 'days': n,
                          'forecast_days': n - OBSERVED_DAYS_IN_FALLBACK} for n in (4, 5)}
    return primary, fallback


OBSERVED_DAYS_IN_FALLBACK = 3
HYBRID_PRIMARY, HYBRID_FALLBACK = hybrid_envelopes(SIMULATION_CONFIG.get('hybrid_envelopes'))
FALLBACK_4DAY, FALLBACK_5DAY = HYBRID_FALLBACK          # the fallback chain, in order
import config as _config                                  # sowing messages for the envelopes in use
_config._hybrid_templates(HYBRID_PRIMARY, HYBRID_FALLBACK)
DAILY_PATTERNS = {
    '18mm_2days': {'mm': 18.0, 'days': 2},
    '10mm_3days': {'mm': 10.0, 'days': 3},
    '5mm_5days': {'mm': 5.0, 'days': 5},
}

_CSV_CACHE = {}


def _as_date(d):
    if isinstance(d, pd.Timestamp):
        return d.date()
    if isinstance(d, datetime):
        return d.date()
    if isinstance(d, date):
        return d
    return datetime.strptime(str(d)[:10], '%Y-%m-%d').date()


def _as_datetime(d):
    return datetime.combine(_as_date(d), datetime.min.time())


def _load_rain_series(path):
    """Return {date: rain_mm} for a weather CSV (cached)."""
    if path not in _CSV_CACHE:
        df = pd.read_csv(path)
        if 'date' not in df.columns:
            raise ValueError(f"{path} has no 'date' column")
        for col in ('forecast_rain', 'actual_rain', 'rain'):
            if col in df.columns:
                rain_col = col
                break
        else:
            raise ValueError(f"{path} has no rain column (columns: {list(df.columns)})")
        df['date'] = pd.to_datetime(df['date']).dt.date
        df[rain_col] = pd.to_numeric(df[rain_col], errors='coerce').fillna(0.0)
        _CSV_CACHE[path] = dict(zip(df['date'], df[rain_col].astype(float)))
        logger.info(f"Loaded {len(_CSV_CACHE[path])} days of '{rain_col}' from {path}")
    return _CSV_CACHE[path]


_LEAD_CACHE = {}


def _load_forecast_leads(path):
    """Archived forecasts by lead time: [ {date: rain} for lead 0, 1, ... ] or None if the CSV has
    no lead0..leadN columns (then the single 'rain' column is used for every lead)."""
    if path not in _LEAD_CACHE:
        df = pd.read_csv(path)
        leads = sorted(int(c[4:]) for c in df.columns if c.startswith('lead') and c[4:].isdigit())
        if not leads:
            _LEAD_CACHE[path] = None
        else:
            dates = pd.to_datetime(df['date']).dt.date
            _LEAD_CACHE[path] = [
                {d: float(v) for d, v in zip(dates, pd.to_numeric(df[f'lead{k}'], errors='coerce')) if pd.notna(v)}
                for k in range(max(leads) + 1)]
            logger.info(f"Loaded forecasts for leads 0-{max(leads)} from {path}")
    return _LEAD_CACHE[path]


class TriggerEngine:
    def __init__(self, weather_db_path, forecast_csv_path, strategy=None):
        # weather_db_path is the observed-weather CSV (name kept for compatibility)
        self.actual_path = weather_db_path
        self.forecast_path = forecast_csv_path
        self.strategy = (strategy or SIMULATION_CONFIG['trigger_strategy']).lower()
        if self.strategy not in ('hybrid', 'daily'):
            raise ValueError(f"Unknown TRIGGER_STRATEGY '{self.strategy}' (use 'hybrid' or 'daily')")
        self.last_verification = {}
        self.forecast_bias = SIMULATION_CONFIG.get('forecast_bias', 'none').lower()
        self._factor_cache = {}
        self.windows = self._parse_windows(SIMULATION_CONFIG.get('planting_windows', ''))

    @staticmethod
    def _parse_windows(spec):
        """'02-15:04-30,09-01:11-30' -> [((2, 15), (4, 30)), ((9, 1), (11, 30))]"""
        windows = []
        for part in filter(None, (p.strip() for p in (spec or '').split(','))):
            a, b = part.split(':')
            windows.append((tuple(int(x) for x in a.split('-')), tuple(int(x) for x in b.split('-'))))
        return windows

    def in_planting_window(self, d):
        if not self.windows:
            return True
        md = (_as_date(d).month, _as_date(d).day)
        for start, end in self.windows:
            if (start <= md <= end) if start <= end else (md >= start or md <= end):
                return True
        return False

    def forecast_factor(self, current):
        """Multiplier applied to forecast rain for decisions made on `current`."""
        if self.forecast_bias in ('', 'none'):
            return 1.0
        kind, _, value = self.forecast_bias.partition(':')
        if kind == 'static':
            return float(value)
        if kind != 'rolling':
            raise ValueError(f"Unknown FORECAST_BIAS '{self.forecast_bias}'")
        current = _as_date(current)
        if current not in self._factor_cache:
            n = int(value)
            fc_series = _load_rain_series(self.forecast_path)
            obs_series = _load_rain_series(self.actual_path)
            days = [current - timedelta(days=k) for k in range(1, n + 1)]
            fc = sum(fc_series.get(d, 0.0) for d in days if d in obs_series)
            obs = sum(obs_series[d] for d in days if d in obs_series and d in fc_series)
            # too little rain in the window to estimate a ratio: no correction
            factor = 1.0 if fc < 20.0 else min(max(obs / fc, 0.3), 1.5)
            self._factor_cache[current] = factor
        return self._factor_cache[current]

    # ------------------------------------------------------------------ data
    def _rain(self, source, start, days, issued_on=None):
        """List of daily rain values for `days` days from `start`; None if any day is missing.
        Forecast values are the forecast issued on the decision day `issued_on` (lead = target date
        minus issue date) when the forecast file has lead columns, and are optionally bias-corrected."""
        start = _as_date(start)
        if source == 'forecast':
            issued = _as_date(issued_on or start)
            factor = self.forecast_factor(issued)
            leads = _load_forecast_leads(self.forecast_path)
            if leads:
                values = []
                for k in range(days):
                    d = start + timedelta(days=k)
                    lead = min(max((d - issued).days, 0), len(leads) - 1)
                    if d not in leads[lead]:
                        return None
                    values.append(leads[lead][d] * factor)
                return values
        else:
            factor = 1.0
        series = _load_rain_series(self.forecast_path if source == 'forecast' else self.actual_path)
        values = []
        for k in range(days):
            d = start + timedelta(days=k)
            if d not in series:
                return None
            values.append(series[d] * factor)
        return values

    @staticmethod
    def pattern_days(pattern_name):
        for table in (HYBRID_PRIMARY, HYBRID_FALLBACK, DAILY_PATTERNS):
            if pattern_name in table:
                return table[pattern_name]['days']
        raise ValueError(f"Unknown pattern {pattern_name}")

    def _make_trigger(self, name, stage, window_start, days, rain_amount, current_date, sowing_date=None):
        window_start = _as_datetime(window_start)
        end = window_start + timedelta(days=days - 1)
        return {
            'pattern_name': name,
            'stage': stage,
            'start_date': window_start,
            'end_date': end,
            'sowing_date': sowing_date or (end + timedelta(days=1)),
            'rain_amount': round(float(rain_amount), 2),
            'rain_days': days,
            'event_sim_date': _as_date(current_date).strftime('%Y-%m-%d'),
        }

    # ------------------------------------------------------- initial triggers
    def detect_initial_triggers(self, current_date):
        """Scan the forecast from current_date; returns triggers sorted by sowing date."""
        current = _as_date(current_date)
        triggers = []
        alert_end = SIMULATION_CONFIG.get('alert_end_date')
        if alert_end and current > _as_date(alert_end):
            return triggers          # evaluation window closed: let crops finish, issue no new alerts
        if self.strategy == 'hybrid':
            lookahead = SIMULATION_CONFIG['hybrid_lookahead_days']
            for name, p in HYBRID_PRIMARY.items():
                for offset in range(0, lookahead - p['days'] + 1):
                    rain = self._rain('forecast', current + timedelta(days=offset), p['days'], current)
                    if rain is None:
                        break
                    total = sum(rain)
                    if p['min_mm'] <= total <= p['max_mm']:
                        triggers.append(self._make_trigger(name, 'primary', current + timedelta(days=offset),
                                                           p['days'], total, current))
                        break
        else:
            lookahead = SIMULATION_CONFIG['daily_lookahead_days']
            for name, p in DAILY_PATTERNS.items():
                if p['days'] > lookahead:
                    continue
                for offset in range(0, lookahead - p['days'] + 1):
                    rain = self._rain('forecast', current + timedelta(days=offset), p['days'], current)
                    if rain is None:
                        break
                    if all(r >= p['mm'] for r in rain):
                        triggers.append(self._make_trigger(name, 'daily', current + timedelta(days=offset),
                                                           p['days'], sum(rain), current))
                        break
        outside = [t for t in triggers if not self.in_planting_window(t['sowing_date'])]
        for t in outside:
            logger.info(f"TRIGGER {t['pattern_name']} ignored: sowing {t['sowing_date'].date()} outside planting windows")
        triggers = [t for t in triggers if self.in_planting_window(t['sowing_date'])]
        triggers.sort(key=lambda t: (t['sowing_date'], t['rain_days']))
        for t in triggers:
            logger.info(f"TRIGGER {t['pattern_name']} ({t['stage']}): {t['rain_amount']}mm forecast "
                        f"{t['start_date'].date()}..{t['end_date'].date()}, sow {t['sowing_date'].date()}")
        return triggers

    def check_sowing_conditions(self, current_date):
        return self.detect_initial_triggers(current_date)

    # ----------------------------------------------------------- verification
    def verify_trigger_conditions(self, trigger, verification_date):
        """Check OBSERVED rain over the trigger's rain window against its rule."""
        name = trigger['pattern_name']
        start = _as_date(trigger['start_date'])
        days = (_as_date(trigger['end_date']) - start).days + 1
        rain = self._rain('actual', start, days)
        if rain is None:
            self.last_verification = {'passed': False, 'reason': 'No observed weather for window', 'observed_mm': None}
            logger.warning(f"VERIFY {name}: no observed data for {start} (+{days}d)")
            return False
        total = round(sum(rain), 2)

        if name in HYBRID_PRIMARY or name in HYBRID_FALLBACK:
            p = HYBRID_PRIMARY.get(name) or HYBRID_FALLBACK[name]
            passed = p['min_mm'] <= total <= p['max_mm']
            rule = f"{p['min_mm']}-{p['max_mm']}mm over {days} days"
        elif name in DAILY_PATTERNS:
            p = DAILY_PATTERNS[name]
            passed = all(r >= p['mm'] for r in rain)
            rule = f">={p['mm']}mm on each of {days} days"
        else:
            raise ValueError(f"Unknown pattern for verification: {name}")

        reason = 'Rain conditions met' if passed else 'Rain conditions not met'
        self.last_verification = {'passed': passed, 'reason': reason, 'observed_mm': total,
                                  'observed_daily': [round(r, 2) for r in rain], 'rule': rule}
        logger.info(f"VERIFY {name} {start}..{_as_date(trigger['end_date'])}: observed {total}mm "
                    f"{[round(r, 1) for r in rain]} vs {rule} -> {'PASS' if passed else 'FAIL'}")
        return passed

    # ------------------------------------------------------------ re-analysis
    def reanalyze_after_failure(self, failed_alert, current_date):
        """Look for a new sowing opportunity after a failed verification on current_date."""
        current = _as_date(current_date)
        name = failed_alert['pattern_name']

        if self.strategy == 'hybrid':
            if name in HYBRID_PRIMARY:
                candidates = [FALLBACK_4DAY, FALLBACK_5DAY]
            elif name == FALLBACK_4DAY:
                candidates = [FALLBACK_5DAY]
            else:
                logger.info(f"RE-ANALYSIS: {name} was the last fallback, chain ends")
                return None
            for cname in candidates:
                p = HYBRID_FALLBACK[cname]
                obs = self._rain('actual', current - timedelta(days=OBSERVED_DAYS_IN_FALLBACK),
                                 OBSERVED_DAYS_IN_FALLBACK)
                fc = self._rain('forecast', current, p['forecast_days'], current)
                if obs is None or fc is None:
                    continue
                total = sum(obs) + sum(fc)
                logger.info(f"RE-ANALYSIS {cname}: observed {[round(r, 1) for r in obs]} + "
                            f"forecast {[round(r, 1) for r in fc]} = {total:.1f}mm "
                            f"(need {p['min_mm']}-{p['max_mm']})")
                if p['min_mm'] <= total <= p['max_mm']:
                    t = self._make_trigger(cname, 'fallback', current - timedelta(days=OBSERVED_DAYS_IN_FALLBACK),
                                           p['days'], total, current)
                    if not self.in_planting_window(t['sowing_date']):
                        logger.info(f"RE-ANALYSIS {cname} ignored: sowing {t['sowing_date'].date()} outside planting windows")
                        return None
                    return t
            return None

        # daily baseline: re-scan the forecast within 5 days of the original detection
        original_start = _as_date(failed_alert['start_date'])
        original_sowing = _as_date(failed_alert['sowing_date'])
        if current > original_start + timedelta(days=5):
            logger.info("RE-ANALYSIS: window expired")
            return None
        for t in self.detect_initial_triggers(current):
            if abs((_as_date(t['sowing_date']) - original_sowing).days) >= 2:
                t['stage'] = 'daily-retry'
                return t
        return None
