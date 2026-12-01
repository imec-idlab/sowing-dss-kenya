"""Blocked cross-validation of the bias correction against the sensor node.

The sensor days are split into K contiguous blocks. For each block, the correction is fitted on the
other blocks and applied to the gridded data of the held-out block, which is then compared with the
sensor. Reported: MAE and mean bias before and after correction, plus rain totals and wet-day counts.

  python validate_correction.py [--k 4] [--out output/validation.json]
"""
import argparse
import json

import numpy as np
import pandas as pd

import weather_pipeline as wp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--k', type=int, default=4)
    ap.add_argument('--out', default='output/validation.json')
    ap.add_argument('--cache', default='cache')
    a = ap.parse_args()

    site = wp.Site()
    sensor = wp.sensor_daily(site)
    grid = wp.openmeteo_archive(site, sensor.index.min().date(), sensor.index.max().date(), a.cache)
    days = sensor.index.intersection(grid.index)
    blocks = np.array_split(np.array(days), a.k)

    rows = []
    for b in blocks:
        test = pd.DatetimeIndex(b)
        train = days.difference(test)
        c = wp.fit_correction(sensor.loc[train], grid.loc[train])
        raw = grid.loc[test]
        cor = wp.apply_correction(raw, c)
        obs = sensor.loc[test]
        rows.append(pd.DataFrame({
            **{f'{v}_obs': obs[v] for v in ('maxt', 'mint', 'rh', 'rain')},
            **{f'{v}_raw': raw[v] for v in ('maxt', 'mint', 'rh', 'rain')},
            **{f'{v}_cor': cor[v] for v in ('maxt', 'mint', 'rh', 'rain')},
        }))
    r = pd.concat(rows)

    res = {'n_days': int(len(r)), 'k_blocks': a.k, 'period': [str(r.index.min().date()), str(r.index.max().date())]}
    print(f"held-out days: {len(r)} ({res['period'][0]} .. {res['period'][1]}), {a.k} blocks")
    print(f"{'variable':10s} {'MAE raw':>8s} {'MAE cor':>8s} {'change':>8s} {'bias raw':>9s} {'bias cor':>9s}")
    for v in ('maxt', 'mint', 'rh', 'rain'):
        e_raw = r[f'{v}_raw'] - r[f'{v}_obs']
        e_cor = r[f'{v}_cor'] - r[f'{v}_obs']
        m_raw, m_cor = e_raw.abs().mean(), e_cor.abs().mean()
        res[v] = {'mae_raw': round(m_raw, 3), 'mae_corrected': round(m_cor, 3),
                  'mae_change_pct': round(100 * (m_cor - m_raw) / m_raw, 1),
                  'bias_raw': round(e_raw.mean(), 3), 'bias_corrected': round(e_cor.mean(), 3)}
        print(f'{v:10s} {m_raw:8.2f} {m_cor:8.2f} {res[v]["mae_change_pct"]:+7.1f}% {e_raw.mean():+9.2f} {e_cor.mean():+9.2f}')
    for k, col in (('observed', 'rain_obs'), ('raw', 'rain_raw'), ('corrected', 'rain_cor')):
        res[f'rain_total_{k}'] = round(float(r[col].sum()), 1)
        res[f'wet_days_{k}'] = int((r[col] >= wp.WET_DAY_MM).sum())
    print(f"rain totals  observed {res['rain_total_observed']} mm, raw {res['rain_total_raw']} mm, "
          f"corrected {res['rain_total_corrected']} mm")
    print(f"wet days >=1 mm  observed {res['wet_days_observed']}, raw {res['wet_days_raw']}, "
          f"corrected {res['wet_days_corrected']}")
    with open(a.out, 'w') as fh:
        json.dump(res, fh, indent=2)


if __name__ == '__main__':
    main()
