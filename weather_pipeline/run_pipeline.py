"""Build the bias-corrected Siaya weather record.

  python run_pipeline.py                         # 2015-01-01 .. today + 7-day forecast, refit correction
  python run_pipeline.py --start 2023-01-01 --end 2024-12-31 --no-forecast --dss-actual out/weather_actual.csv

Outputs (in --out): siaya_weather.met, siaya_weather_daily.csv, bias_correction.json
"""
import argparse
import os
from datetime import date, timedelta

import pandas as pd

import weather_pipeline as wp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--start', default='2015-01-01')
    ap.add_argument('--end', default=None, help='last day of the archive part (default: 6 days ago)')
    ap.add_argument('--forecast-days', type=int, default=7)
    ap.add_argument('--no-forecast', action='store_true')
    ap.add_argument('--out', default='output')
    ap.add_argument('--cache', default='cache')
    ap.add_argument('--correction', default=None, help='use a saved correction instead of refitting')
    ap.add_argument('--dss-actual', default=None, help='also write a CSV in the sowing-DSS weather format')
    a = ap.parse_args()

    site = wp.Site()
    os.makedirs(a.out, exist_ok=True)
    end = a.end or str(date.today() - timedelta(days=6))      # archive lags real time by ~5 days

    sensor = wp.sensor_daily(site)
    print(f'sensor: {len(sensor)} QC-passed days'
          + (f' ({sensor.index.min().date()} .. {sensor.index.max().date()})' if len(sensor) else ''))

    archive = wp.openmeteo_archive(site, a.start, end, a.cache)
    print(f'archive: {len(archive)} days ({archive.index.min().date()} .. {archive.index.max().date()})')

    if a.correction:
        corr = wp.Correction.load(a.correction)
        print(f'correction: loaded {a.correction}')
    else:
        s0, s1 = sensor.index.min().date(), sensor.index.max().date()
        overlap = archive if (str(s0) >= a.start and str(s1) <= end) else wp.openmeteo_archive(site, s0, s1, a.cache)
        corr = wp.fit_correction(sensor, overlap)
        corr.save(os.path.join(a.out, 'bias_correction.json'))
        print(f'correction: fitted on {corr.n_days} days {corr.fitted_on}')
    print(f'  maxt {corr.maxt_add:+.2f} C, mint {corr.mint_add:+.2f} C, rh {corr.rh_add:+.1f} %, '
          f'rain: zero at <= {corr.rain_threshold:.2f} mm, intensity x{corr.rain_scale:.2f}, wind x{corr.wind_factor:.3f}')

    corrected = wp.apply_correction(archive, corr)
    corrected['source'] = 'archive_corrected'
    if not a.no_forecast:
        fc = wp.apply_correction(wp.openmeteo_forecast(site, a.forecast_days), corr)
        fc['source'] = 'forecast_corrected'
        corrected = pd.concat([corrected, fc[~fc.index.isin(corrected.index)]])
    radn = pd.concat([archive['radn'], corrected['radn']])
    radn = radn[~radn.index.duplicated()]

    in_range = sensor[(sensor.index >= pd.Timestamp(a.start)) & (sensor.index <= corrected.index.max())]
    daily = wp.merge(in_range, corrected, radn)
    daily.round(2).to_csv(os.path.join(a.out, 'siaya_weather_daily.csv'))
    wp.write_met(daily, os.path.join(a.out, 'siaya_weather.met'), site, corr)
    print(f'written: {len(daily)} days, sources {daily["source"].value_counts().to_dict()}')

    if a.dss_actual:
        dss = daily.rename(columns={'maxt': 'tmax', 'mint': 'tmin'})[['tmax', 'tmin', 'rain', 'radn', 'rh', 'wind']]
        dss.index.name = 'date'
        dss.round(2).to_csv(a.dss_actual)
        print(f'DSS weather file: {a.dss_actual}')


if __name__ == '__main__':
    main()
