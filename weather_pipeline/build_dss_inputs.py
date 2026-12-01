"""Weather inputs for the sowing-DSS evaluation.

  weather_actual.csv    observed daily weather: sensor days where available, otherwise the
                        bias-corrected Open-Meteo archive (columns date,tmax,tmin,rain,radn,rh,wind)
  weather_forecast.csv  archived Open-Meteo rain forecasts by lead time, bias-corrected against the
                        sensor rain gauge (columns date,lead0..lead4[,raw_lead0..raw_lead4],rain)
  forecast_correction.json, dss_inputs_report.json

  python build_dss_inputs.py --start 2024-01-01 --end 2026-06-30 --out ../it4/data_v2
"""
import argparse
import json
import os

import numpy as np
import pandas as pd

import weather_pipeline as wp

LEADS = 5


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--start', default='2024-01-01')
    ap.add_argument('--end', default='2026-06-30')
    ap.add_argument('--out', required=True)
    ap.add_argument('--cache', default='cache')
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    site = wp.Site()
    report = {}

    # ---- observed
    sensor = wp.sensor_daily(site)
    s0, s1 = sensor.index.min().date(), sensor.index.max().date()
    corr = wp.fit_correction(sensor, wp.openmeteo_archive(site, s0, s1, a.cache))
    corr.save(os.path.join(a.out, 'archive_correction.json'))
    archive = wp.openmeteo_archive(site, a.start, a.end, a.cache)
    corrected = wp.apply_correction(archive, corr)
    corrected['source'] = 'archive_corrected'
    in_range = sensor[(sensor.index >= pd.Timestamp(a.start)) & (sensor.index <= pd.Timestamp(a.end))]
    daily = wp.merge(in_range, corrected, archive['radn'])
    actual = daily.rename(columns={'maxt': 'tmax', 'mint': 'tmin'})[['tmax', 'tmin', 'rain', 'radn', 'rh', 'wind', 'source']]
    actual.round(2).to_csv(os.path.join(a.out, 'weather_actual.csv'))
    yearly = pd.DataFrame({'raw': archive['rain'], 'corrected': actual['rain']}).groupby(lambda d: d.year).sum().round(0)
    report['observed'] = {'days': len(actual), 'sources': actual['source'].value_counts().to_dict(),
                          'annual_rain_mm': yearly.to_dict(orient='index')}

    # ---- forecasts
    fc = wp.openmeteo_forecast_archive(site, a.start, a.end, LEADS, a.cache)
    j = sensor[['rain']].join(fc, how='inner').dropna()
    pooled_obs = pd.concat([j['rain']] * LEADS)
    pooled_fc = pd.concat([j[f'lead{k}'] for k in range(LEADS)])
    thr, scale = wp.fit_loci(pooled_obs.reset_index(drop=True), pooled_fc.reset_index(drop=True))
    fcorr = {'method': 'LOCI pooled over leads 0-4', 'fitted_on': [str(j.index.min().date()), str(j.index.max().date())],
             'n_days': len(j), 'rain_threshold': thr, 'rain_scale': scale}
    with open(os.path.join(a.out, 'forecast_correction.json'), 'w') as fh:
        json.dump(fcorr, fh, indent=2)
    out = pd.DataFrame(index=fc.index)
    for k in range(LEADS):
        out[f'lead{k}'] = wp.apply_loci(fc[f'lead{k}'].values, thr, scale)
        out.loc[fc[f'lead{k}'].isna(), f'lead{k}'] = np.nan
    for k in range(LEADS):
        out[f'raw_lead{k}'] = fc[f'lead{k}']
    out['rain'] = out['lead1']          # single-value fallback for tools that ignore lead time
    first_complete = out[[f'lead{k}' for k in range(LEADS)]].dropna().index.min()
    out.round(2).to_csv(os.path.join(a.out, 'weather_forecast.csv'))

    # ---- forecast quality against the corrected observed record (whole period) and the gauge
    q = {}
    obs = actual['rain']
    for k in range(LEADS):
        for kind, col in (('raw', f'raw_lead{k}'), ('corrected', f'lead{k}')):
            x = pd.DataFrame({'o': obs, 'f': out[col]}).dropna()
            three_o = x['o'].rolling(3).sum()
            three_f = x['f'].rolling(3).sum()
            q[f'lead{k}_{kind}'] = {
                'days': len(x), 'total_ratio_fc_obs': round(x['f'].sum() / x['o'].sum(), 2),
                'wet_days_fc': int((x['f'] >= 1).sum()), 'wet_days_obs': int((x['o'] >= 1).sum()),
                'r_daily': round(x['o'].corr(x['f']), 2), 'r_3day_totals': round(three_o.corr(three_f), 2)}
    report['forecast'] = {'first_complete_day': str(first_complete.date()), 'correction': fcorr, 'quality': q}
    with open(os.path.join(a.out, 'dss_inputs_report.json'), 'w') as fh:
        json.dump(report, fh, indent=2, default=str)

    print(f"observed: {len(actual)} days, {report['observed']['sources']}")
    print('annual rain (mm), raw archive vs corrected:')
    print(yearly.to_string())
    print(f"forecast: complete from {first_complete.date()}; correction fitted on {len(j)} sensor days: "
          f"zero at <= {thr:.2f} mm, intensity x{scale:.2f}")
    print(f"{'lead':6s} {'ratio raw':>9s} {'ratio cor':>9s} {'wet raw':>8s} {'wet cor':>8s} {'wet obs':>8s} {'r3d raw':>8s} {'r3d cor':>8s}")
    for k in range(LEADS):
        r, c = q[f'lead{k}_raw'], q[f'lead{k}_corrected']
        print(f"lead{k:<2d} {r['total_ratio_fc_obs']:9.2f} {c['total_ratio_fc_obs']:9.2f} {r['wet_days_fc']:8d} "
              f"{c['wet_days_fc']:8d} {r['wet_days_obs']:8d} {r['r_3day_totals']:8.2f} {c['r_3day_totals']:8.2f}")


if __name__ == '__main__':
    main()
