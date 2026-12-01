"""Siaya weather pipeline: on-farm sensors + Open-Meteo (ERA5-based archive and forecast),
with the gridded data bias-corrected against the sensor node.

Sources
  sensors   Libelium node at the Siaya site (ATMOS 14, WS-3000, SP-510, TEROS 12), 10-min readings
  archive   Open-Meteo historical weather API (ERA5 / ERA5-Land reanalysis, 'best_match')
  forecast  Open-Meteo forecast API (next days)

Steps
  1. sensors: quality control (range checks, >= 80 % of readings per day) and daily aggregation
  2. gridded: download archive + forecast for the node location
  3. bias correction fitted on days where both exist:
       maxt, mint, rh          additive (linear scaling)
       rain                    local intensity scaling (LOCI): wet-day threshold + intensity factor
       wind                    10 m -> 2 m log-profile conversion (sensor wind judged unreliable)
       radn                    not corrected (pyranometer reads ~720 W/m2 at night: offset fault)
  4. merge: sensor values where a QC-passed sensor day exists, otherwise bias-corrected gridded data
  5. write APSIM .met and a daily CSV (one row per day, with the source of every row)
"""
import json
import os
import sqlite3
from dataclasses import dataclass, asdict, field
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import requests

TZ = 'Africa/Nairobi'
UTC_OFFSET_H = 3
READINGS_PER_DAY = 144          # default when a day's sampling interval cannot be estimated
MIN_COMPLETENESS = 0.8
WET_DAY_MM = 1.0                # sensor wet-day threshold for LOCI
WIND_10M_TO_2M = 4.87 / np.log(67.8 * 10 - 5.42)   # FAO-56 eq. 47, = 0.748

RANGES = {  # physically plausible limits for single 10-min readings
    'ATMOS14_temperature': (-5, 45), 'ATMOS14_humidity': (1, 100), 'ATMOS14_pressure_vapor': (0.1, 6),
    'WS3000_wind_speed': (0, 150), 'WS3000_precipitation': (0, 50),
}


@dataclass
class Site:
    name: str = 'Siaya (South Alego)'
    node: str = os.environ.get('SENSOR_NODE', 'ONE20383534533250190040001D')
    sensor_db: str = os.environ.get('SENSOR_DB', '/var/lib/libelium/sensor_readings.db')
    latitude: float = float(os.environ.get('SITE_LAT', '0.0187'))
    longitude: float = float(os.environ.get('SITE_LON', '34.3238'))


# ----------------------------------------------------------------------------- 1. sensors
def sensor_daily(site: Site) -> pd.DataFrame:
    """Daily weather from the sensor node; only days passing quality control are returned."""
    if not os.path.exists(site.sensor_db):
        return pd.DataFrame()
    con = sqlite3.connect(f'file:{site.sensor_db}?mode=ro', uri=True)
    raw = pd.read_sql('SELECT value_variable AS s, variable_name AS v, value_measure AS x, timestamp '
                      'FROM sensor_readings WHERE device_serial = ?', con, params=(site.node,))
    con.close()
    if raw.empty:
        return pd.DataFrame()
    raw['k'] = raw['s'] + '_' + raw['v']
    raw = raw[raw['k'].isin(RANGES)].drop_duplicates(['k', 'timestamp'])
    raw['x'] = pd.to_numeric(raw['x'], errors='coerce')
    lo = raw['k'].map(lambda k: RANGES[k][0])
    hi = raw['k'].map(lambda k: RANGES[k][1])
    raw = raw[(raw['x'] >= lo) & (raw['x'] <= hi)]
    raw['date'] = (pd.to_datetime(raw['timestamp'], unit='s') + pd.Timedelta(hours=UTC_OFFSET_H)).dt.normalize()
    g = raw.groupby(['date', 'k'])['x']
    mx, mn, mean, tot, cnt = (g.max().unstack(), g.min().unstack(), g.mean().unstack(),
                              g.sum().unstack(), g.count().unstack())
    out = pd.DataFrame({
        'maxt': mx['ATMOS14_temperature'], 'mint': mn['ATMOS14_temperature'],
        'rh': mean['ATMOS14_humidity'], 'vp': mean['ATMOS14_pressure_vapor'] * 10,   # kPa -> hPa
        'rain': tot['WS3000_precipitation'],                                           # tips per interval
        'wind_sensor': mean['WS3000_wind_speed'] / 3.6,                                # km/h -> m/s
    })
    # expected readings per day from that day's own sampling interval (10 min until 2025, 5 min from 2026)
    t = raw[raw['k'] == 'ATMOS14_temperature'].sort_values('timestamp')
    step = t.groupby('date')['timestamp'].apply(lambda s: s.diff().median()).clip(lower=60)
    per_day = (86400 / step).round().reindex(cnt.index).fillna(READINGS_PER_DAY)
    need = MIN_COMPLETENESS * per_day
    ok = (cnt['ATMOS14_temperature'] >= need) & (cnt['WS3000_precipitation'] >= need) & (cnt['ATMOS14_humidity'] >= need)
    out = out[ok.reindex(out.index, fill_value=False)]
    out.index.name = 'date'
    return out


# ----------------------------------------------------------------------------- 2. gridded
DAILY_VARS = ('temperature_2m_max,temperature_2m_min,precipitation_sum,relative_humidity_2m_mean,'
              'wind_speed_10m_mean,shortwave_radiation_sum,vapour_pressure_deficit_max')


def _om_frame(d):
    df = pd.DataFrame({
        'maxt': d['temperature_2m_max'], 'mint': d['temperature_2m_min'], 'rain': d['precipitation_sum'],
        'rh': d['relative_humidity_2m_mean'], 'wind10': d['wind_speed_10m_mean'],
        'radn': d['shortwave_radiation_sum'],
    }, index=pd.to_datetime(d['time']))
    df.index.name = 'date'
    return df.astype(float)


def openmeteo_archive(site: Site, start, end, cache_dir=None) -> pd.DataFrame:
    """ERA5-based daily archive; cached per request so reruns are reproducible offline."""
    cache = os.path.join(cache_dir, f'archive_{start}_{end}.csv') if cache_dir else None
    if cache and os.path.exists(cache):
        return pd.read_csv(cache, parse_dates=['date'], index_col='date')
    r = requests.get('https://archive-api.open-meteo.com/v1/archive', timeout=120, params={
        'latitude': site.latitude, 'longitude': site.longitude, 'start_date': str(start), 'end_date': str(end),
        'daily': DAILY_VARS.replace(',vapour_pressure_deficit_max', ''), 'timezone': TZ, 'wind_speed_unit': 'ms'})
    r.raise_for_status()
    df = _om_frame(r.json()['daily'])
    if cache:
        os.makedirs(cache_dir, exist_ok=True)
        df.to_csv(cache)
    return df


def openmeteo_forecast(site: Site, days=7) -> pd.DataFrame:
    r = requests.get('https://api.open-meteo.com/v1/forecast', timeout=120, params={
        'latitude': site.latitude, 'longitude': site.longitude, 'forecast_days': days,
        'daily': DAILY_VARS.replace(',vapour_pressure_deficit_max', ''), 'timezone': TZ, 'wind_speed_unit': 'ms'})
    r.raise_for_status()
    return _om_frame(r.json()['daily'])


def openmeteo_forecast_archive(site: Site, start, end, leads=5, cache_dir=None) -> pd.DataFrame:
    """Archived daily rain forecasts by lead time (Open-Meteo previous-runs API).

    Column lead<k> at date T is the forecast for T issued k days earlier (lead0 = run of day T).
    Downloaded in 3-month chunks of hourly data and summed per local day; complete from Feb 2024."""
    cache = os.path.join(cache_dir, f'forecast_archive_{start}_{end}_{leads}.csv') if cache_dir else None
    if cache and os.path.exists(cache):
        return pd.read_csv(cache, parse_dates=['date'], index_col='date')
    names = ['precipitation'] + [f'precipitation_previous_day{k}' for k in range(1, leads)]
    parts = []
    for s in pd.date_range(start, end, freq='3MS').union([pd.Timestamp(start)]):
        e = min(s + pd.DateOffset(months=3) - pd.Timedelta(days=1), pd.Timestamp(end))
        if s > e:
            continue
        r = requests.get('https://previous-runs-api.open-meteo.com/v1/forecast', timeout=180, params={
            'latitude': site.latitude, 'longitude': site.longitude, 'start_date': str(s.date()),
            'end_date': str(e.date()), 'hourly': ','.join(names), 'timezone': TZ})
        r.raise_for_status()
        h = pd.DataFrame(r.json()['hourly'])
        h['date'] = pd.to_datetime(h['time']).dt.normalize()
        # a day counts only if all 24 hours are present for that lead
        daily = h.groupby('date')[names].agg(lambda x: x.sum() if x.notna().all() else np.nan)
        parts.append(daily)
    df = pd.concat(parts)
    df = df[~df.index.duplicated()].sort_index()
    df.columns = [f'lead{k}' for k in range(leads)]
    df.index.name = 'date'
    if cache:
        os.makedirs(cache_dir, exist_ok=True)
        df.to_csv(cache)
    return df


# ----------------------------------------------------------------------------- 3. bias correction
@dataclass
class Correction:
    fitted_on: list = field(default_factory=list)      # [first day, last day]
    n_days: int = 0
    maxt_add: float = 0.0
    mint_add: float = 0.0
    rh_add: float = 0.0
    rain_threshold: float = 0.0     # gridded rain at or below this is set to 0 (LOCI)
    rain_scale: float = 1.0         # intensity factor above the threshold (LOCI)
    wind_factor: float = WIND_10M_TO_2M
    notes: str = ''

    def save(self, path):
        with open(path, 'w') as fh:
            json.dump(asdict(self), fh, indent=2)

    @classmethod
    def load(cls, path):
        with open(path) as fh:
            return cls(**json.load(fh))


def fit_loci(obs_rain: pd.Series, grid_rain: pd.Series):
    """Local intensity scaling (Schmidli et al. 2006): returns (threshold, scale)."""
    wet_freq = (obs_rain >= WET_DAY_MM).mean()
    if wet_freq <= 0:
        return float(grid_rain.max()), 0.0
    threshold = float(np.quantile(grid_rain, 1 - wet_freq))
    obs_int = obs_rain[obs_rain >= WET_DAY_MM].mean() - WET_DAY_MM
    grid_wet = grid_rain[grid_rain > threshold]
    grid_int = (grid_wet - threshold).mean() if len(grid_wet) else np.nan
    scale = float(obs_int / grid_int) if grid_int and grid_int > 0 else 1.0
    return threshold, scale


def apply_loci(rain, threshold, scale):
    rain = np.asarray(rain, dtype=float)
    return np.where(rain > threshold, WET_DAY_MM + scale * (rain - threshold), 0.0)


def fit_correction(sensor: pd.DataFrame, grid: pd.DataFrame) -> Correction:
    j = sensor.join(grid, rsuffix='_g', how='inner').dropna(subset=['maxt', 'maxt_g', 'rain', 'rain_g'])
    if len(j) < 10:
        raise ValueError(f'only {len(j)} overlapping days; need at least 10 to fit a correction')
    c = Correction(fitted_on=[str(j.index.min().date()), str(j.index.max().date())], n_days=len(j))
    c.maxt_add = float((j['maxt'] - j['maxt_g']).mean())
    c.mint_add = float((j['mint'] - j['mint_g']).mean())
    c.rh_add = float((j['rh'] - j['rh_g']).mean())
    # LOCI: match the sensor wet-day frequency, then the mean wet-day intensity
    c.rain_threshold, c.rain_scale = fit_loci(j['rain'], j['rain_g'])
    c.notes = ('Temperature and humidity: additive; rain: LOCI with wet-day threshold 1 mm at the gauge; '
               'wind: 10 m to 2 m conversion only; radiation: not corrected (sensor offset fault).')
    return c


def apply_correction(grid: pd.DataFrame, c: Correction) -> pd.DataFrame:
    out = grid.copy()
    out['maxt'] = grid['maxt'] + c.maxt_add
    out['mint'] = grid['mint'] + c.mint_add
    out['rh'] = (grid['rh'] + c.rh_add).clip(1, 100)
    out['rain'] = apply_loci(grid['rain'], c.rain_threshold, c.rain_scale)
    out['wind'] = grid['wind10'] * c.wind_factor
    return out.drop(columns=['wind10'])


# ----------------------------------------------------------------------------- 4/5. merge and write
def add_vp(df):
    """Mean actual vapour pressure (hPa) from mean temperature and RH where not measured."""
    tmean = (df['maxt'] + df['mint']) / 2
    es = 6.108 * np.exp(17.27 * tmean / (tmean + 237.3))
    vp = es * df['rh'] / 100
    df['vp'] = df['vp'].fillna(vp) if 'vp' in df else vp
    return df


def merge(sensor: pd.DataFrame, corrected: pd.DataFrame, radn: pd.Series) -> pd.DataFrame:
    corrected = corrected.copy()
    corrected['source'] = corrected.get('source', 'openmeteo_corrected')
    s = sensor.copy()
    s['source'] = 'sensor'
    s['wind'] = corrected['wind'].reindex(s.index)          # sensor wind not used (see notes)
    s['radn'] = radn.reindex(s.index)                       # pyranometer not used
    out = pd.concat([corrected[~corrected.index.isin(s.index)], s[[c for c in s if c != 'wind_sensor']]])
    out = out.sort_index()
    out = add_vp(out)
    return out[['maxt', 'mint', 'rain', 'radn', 'rh', 'vp', 'wind', 'source']]


def tav_amp(df):
    m = df.groupby(df.index.month)[['maxt', 'mint']].mean().mean(axis=1)
    return float(((df['maxt'] + df['mint']) / 2).mean()), float(m.max() - m.min())


def write_met(df: pd.DataFrame, path: str, site: Site, correction: Correction):
    tav, amp = tav_amp(df)
    src = df['source'].value_counts().to_dict()
    lines = [
        '[weather.met.weather]',
        f'!station name = {site.name}',
        f'!sources: {", ".join(f"{k}={v} days" for k, v in src.items())}',
        f'!bias correction fitted on {correction.n_days} sensor days {correction.fitted_on}',
        f'latitude = {site.latitude:.4f}  (DECIMAL DEGREES)',
        f'longitude = {site.longitude:.4f}  (DECIMAL DEGREES)',
        f'tav = {tav:.2f} (oC) ! annual average ambient temperature',
        f'amp = {amp:.2f} (oC) ! annual amplitude in mean monthly temperature',
        '',
        'year  day   radn   maxt   mint   rain    vp    wind',
        ' ()   ()  (MJ/m^2) (oC)  (oC)   (mm)   (hPa)  (m/s)',
    ]
    for d, r in df.iterrows():
        lines.append(f'{d.year:4d} {d.dayofyear:4d} {r.radn:6.1f} {r.maxt:6.1f} {r.mint:6.1f} {r.rain:6.1f} '
                     f'{r.vp:6.1f} {r.wind:6.2f}')
    with open(path, 'w') as fh:
        fh.write('\n'.join(lines) + '\n')
