# Collects the v2 experiment results (2024-2025, sensor-corrected weather, archived forecasts) into
# results_v2.json and draws the shared figures. Run on the server: python results_v2.py OUT_DIR
import json
import os
import sqlite3
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib import font_manager
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

OUT = sys.argv[1]
os.makedirs(OUT, exist_ok=True)
RUNS = os.path.expanduser('~/apsim_project/runs')
PIPE = os.path.expanduser('~/apsim_project/weather_pipeline')
DATA = os.path.expanduser('~/apsim_project/it4/data/pipeline_2024_2025')
ENV = {'30-45mm_3days': (30, 45), '32-34mm_2days': (32, 34), '40-52mm_4days': (40, 52), '25-35mm_5days': (25, 35),   # published
       '30-50mm_2days': (30, 50), '25-45mm_3days': (25, 45), '35-55mm_4days': (35, 55), '45-55mm_5days': (45, 55)}   # recalibrated
SEASONS = [('Long rains 2024', '2024-03-01', '2024-05-31'), ('Short rains 2024', '2024-10-01', '2024-12-31'),
           ('Long rains 2025', '2025-03-01', '2025-05-31'), ('Short rains 2025', '2025-10-01', '2025-12-31')]
RUNSETS = {'main': ('v2_hybrid', 'v2_daily'), 'uncorrected': ('v2raw_hybrid', 'v2raw_daily'),
           'no_window': ('v2nowin_hybrid', 'v2nowin_daily')}


def run(name):
    d = os.path.join(RUNS, name)
    t = sqlite3.connect(f'file:{d}/databases/triggers.db?mode=ro', uri=True)
    a = pd.read_sql('select id, parent_alert_id parent, condition_detected_date det, predicted_sowing_date sow, '
                    'trigger_type rule, stage, rain_amount fc, observed_rain obs, status, verification_passed ok '
                    'from sowing_alerts order by id', t)
    ap = sqlite3.connect(f'file:{d}/databases/apsim_outputs.db?mode=ro', uri=True)
    h = pd.read_sql('select alert_id id, harvest_date, final_grain_weight*10/1000.0 yield from crop_harvests', ap)
    f = pd.read_sql('select alert_id id, failure_date, failure_reason from crop_failures', ap)
    a = a.merge(h, on='id', how='left').merge(f, on='id', how='left')
    for c in ('det', 'sow', 'harvest_date', 'failure_date'):
        a[c] = pd.to_datetime(a[c])
    a['notice'] = (a['sow'] - a['det']).dt.days
    return a


def summarise(a):
    sown = a[a['ok'] == 1]
    good = sown[sown['yield'] >= 1.0]
    poor = sown[(sown['yield'] < 1.0) & sown['yield'].notna()]
    failed = sown[sown['failure_date'].notna() & sown['yield'].isna()]
    growing = sown[sown['yield'].isna() & sown['failure_date'].isna()]
    cancelled = a[a['status'] == 'failed']
    issued = len(a) - int(a['status'].isin(['detected', 'amended']).sum())
    seasons = sum(any(pd.Timestamp(s) <= d <= pd.Timestamp(e) for d in sown['sow']) for _, s, e in SEASONS)
    below = above = 0
    for _, r in cancelled.iterrows():
        if r['rule'] in ENV:
            lo, hi = ENV[r['rule']]
            below += r['obs'] < lo
            above += r['obs'] > hi
    roots = a['parent'].isna()
    episodes = a.loc[roots, 'id'].tolist()
    def root(i):
        p = a.set_index('id')['parent']
        while pd.notna(p.get(i)):
            i = int(p[i])
        return i
    ep_sown = {root(i) for i in sown['id']}
    pct = lambda n, d: round(100.0 * n / d, 1) if d else None
    return {
        'issued': issued, 'initial': int(roots.sum()), 'reanalysis': int((~roots).sum()),
        'cancelled': len(cancelled), 'cancel_below': int(below), 'cancel_above': int(above),
        'superseded': int((a['status'] == 'superseded').sum()),
        'sown': len(sown), 'seasons_sown': int(seasons), 'good': len(good), 'poor': len(poor),
        'failed': len(failed), 'growing': len(growing),
        'episodes': len(episodes), 'episodes_sown': len(ep_sown),
        'alert_to_sow_pct': pct(len(sown), issued), 'sow_to_harvest_pct': pct(len(good), len(sown) - len(growing)),
        'alert_to_harvest_pct': pct(len(good), issued), 'cancel_pct': pct(len(cancelled), issued),
        'mean_yield': round(float(good['yield'].mean()), 2) if len(good) else None,
        'notice_mean': round(float(a['notice'].mean()), 1), 'notice_min': int(a['notice'].min()),
        'notice_max': int(a['notice'].max()),
        'sown_from_initial': int(sown['parent'].isna().sum()),
        'sowings': [{'alert': int(r['id']), 'rule': r['rule'], 'stage': r['stage'], 'sow': str(r['sow'].date()),
                     'obs': round(float(r['obs']), 1),
                     'harvest': str(r['harvest_date'].date()) if pd.notna(r['harvest_date']) else None,
                     'yield': round(float(r['yield']), 2) if pd.notna(r['yield']) else None,
                     'failure': r['failure_reason'] if pd.notna(r['failure_reason']) else None}
                    for _, r in sown.iterrows()],
    }


res = {'runs': {}}
alerts = {}
for setname, (h, d) in RUNSETS.items():
    for strat, name in (('hybrid', h), ('daily', d)):
        if not os.path.exists(os.path.join(RUNS, name, 'databases', 'triggers.db')):
            continue
        a = run(name)
        alerts[(setname, strat)] = a
        res['runs'][f'{setname}_{strat}'] = summarise(a)
res['pipeline_validation'] = json.load(open(os.path.join(PIPE, 'output', 'validation.json')))
res['archive_correction'] = json.load(open(os.path.join(DATA, 'archive_correction.json')))
res['forecast'] = json.load(open(os.path.join(DATA, 'dss_inputs_report.json')))['forecast']
res['observed_report'] = json.load(open(os.path.join(DATA, 'dss_inputs_report.json')))['observed']
with open(os.path.join(OUT, 'results_v2.json'), 'w') as fh:
    json.dump(res, fh, indent=1, default=str)
print(json.dumps({k: {x: v[x] for x in ('issued', 'sown', 'good', 'poor', 'failed', 'growing', 'alert_to_sow_pct',
                                         'alert_to_harvest_pct', 'mean_yield', 'seasons_sown', 'cancel_below',
                                         'cancel_above')} for k, v in res['runs'].items()}, indent=1))

# ------------------------------------------------------------------ figures
for f in font_manager.findSystemFonts():
    if 'P052' in f:
        font_manager.fontManager.addfont(f)
plt.rcParams.update({'font.family': 'P052', 'font.size': 8.5, 'axes.edgecolor': '#52514e', 'xtick.color': '#52514e',
                     'ytick.color': '#52514e', 'axes.linewidth': 0.6, 'savefig.dpi': 300, 'pdf.fonttype': 42,
                     'legend.fontsize': 7.8})
BLUE, ORANGE, INK, INK2, GRID, WIN = '#2a78d6', '#eb6834', '#0b0b0b', '#52514e', '#e4e3df', '#f0efec'


def save(fig, name):
    for ext in ('png', 'pdf'):
        fig.savefig(os.path.join(OUT, f'{name}.{ext}'), bbox_inches='tight', facecolor='white')
    plt.close(fig)
    print('saved', name)


# timeline 2024-2025
wx = pd.read_csv(os.path.join(DATA, 'weather_actual.csv'), parse_dates=['date'])
start, end = pd.Timestamp('2024-02-01'), pd.Timestamp('2026-04-30')
wx = wx[(wx['date'] >= start) & (wx['date'] <= end)]
fig, axes = plt.subplots(3, 1, figsize=(7.1, 4.9), sharex=True, gridspec_kw={'height_ratios': [1.35, 1, 1], 'hspace': 0.12})
for ax in axes:
    for _, s, e in SEASONS:
        ax.axvspan(pd.Timestamp(s), pd.Timestamp(e) + pd.Timedelta(days=1), color=WIN, lw=0, zorder=0)
    ax.spines[['top', 'right']].set_visible(False)
ax = axes[0]
sensor = wx['source'] == 'sensor'
ax.bar(wx.loc[~sensor, 'date'], wx.loc[~sensor, 'rain'], width=1.0, color=INK2, lw=0, zorder=2)
ax.bar(wx.loc[sensor, 'date'], wx.loc[sensor, 'rain'], width=1.0, color='#1baf7a', lw=0, zorder=2)
ax.set_ylabel('Observed\nrainfall (mm/day)')
ax.yaxis.grid(True, color=GRID, lw=0.5, zorder=1)
ax.set_axisbelow(True)
top = max(60, wx['rain'].max() * 1.08)
ax.set_ylim(0, top)
for lab, s, e in SEASONS:
    ax.text(pd.Timestamp(s) + (pd.Timestamp(e) - pd.Timestamp(s)) / 2, top * 0.97, lab, ha='center', va='top', fontsize=7.2, color=INK2)


def row(ax, a, color, label):
    ax.set_ylim(-1.1, 1.1); ax.set_yticks([]); ax.spines['left'].set_visible(False)
    ax.axhline(0.72, color=GRID, lw=0.6, zorder=1); ax.axhline(0.28, color=GRID, lw=0.6, zorder=1)
    ax.text(-0.01, 0.5, label, transform=ax.transAxes, ha='right', va='center', fontsize=8.5, color=INK)
    for _, r in a.iterrows():
        fb = pd.notna(r['parent'])
        sown = r['ok'] == 1
        ax.scatter(r['sow'], 0.28 if fb else 0.72, marker='^' if fb else 'o', s=34, zorder=4, linewidths=1.0,
                   facecolors=color if sown else 'white', edgecolors=color)
        if sown:
            stop = r['harvest_date'] if pd.notna(r['harvest_date']) else end
            ax.plot([r['sow'], stop], [-0.35, -0.35], color=color, lw=4.5, solid_capstyle='round', zorder=3)
            ax.text(r['sow'] + (stop - r['sow']) / 2, -0.78, f"{r['yield']:.2f} t/ha" if pd.notna(r['yield']) else 'failed',
                    ha='center', va='center', fontsize=7.2, color=INK)


row(axes[1], alerts[('main', 'daily')], ORANGE, 'Daily\nthreshold')
row(axes[2], alerts[('main', 'hybrid')], BLUE, 'Hybrid\ntrigger')
axes[1].spines['bottom'].set_visible(False)
for ax in axes[:2]:
    ax.tick_params(axis='x', which='both', length=0)
axes[2].xaxis.set_major_locator(mdates.MonthLocator(bymonth=[1, 4, 7, 10]))
axes[2].xaxis.set_minor_locator(mdates.MonthLocator())
axes[2].xaxis.set_major_formatter(mdates.DateFormatter('%b %Y'))
axes[2].set_xlim(start, end)
fig.legend(handles=[
    Line2D([], [], marker='o', ls='', mfc='white', mec=INK2, label='Initial alert, cancelled'),
    Line2D([], [], marker='o', ls='', mfc=INK2, mec=INK2, label='Initial alert, sown'),
    Line2D([], [], marker='^', ls='', mfc='white', mec=INK2, label='Fallback alert, cancelled'),
    Line2D([], [], marker='^', ls='', mfc=INK2, mec=INK2, label='Fallback alert, sown'),
    Line2D([], [], color=INK2, lw=4.5, label='Crop in the field (grain yield)'),
    Patch(color='#1baf7a', label='Rain from the Siaya gauge'),
    Patch(color=WIN, label='Planting window')],
    loc='lower center', ncol=4, frameon=False, bbox_to_anchor=(0.53, -0.09), handletextpad=0.4, columnspacing=1.0)
save(fig, 'fig_timeline_2024_2025')

# alert -> sowing -> harvest percentages
m = res['runs']
fig, ax = plt.subplots(figsize=(5.3, 2.6))
steps = [('Alert → sowing', 'alert_to_sow_pct'), ('Sowing → harvest', 'sow_to_harvest_pct'), ('Alert → harvest', 'alert_to_harvest_pct')]
x = np.arange(len(steps)); w = 0.36
for i, (strat, col, lab) in enumerate((('daily', ORANGE, 'Daily threshold'), ('hybrid', BLUE, 'Hybrid trigger'))):
    vals = [m[f'main_{strat}'][k] for _, k in steps]
    bars = ax.bar(x + (i - 0.5) * (w + 0.02), vals, w, color=col, label=lab, zorder=2)
    for b, v in zip(bars, vals):
        ax.text(b.get_x() + b.get_width() / 2, v + 2, f'{v:.1f}%', ha='center', va='bottom', fontsize=7.6, color=INK)
ax.set_xticks(x, [s for s, _ in steps])
ax.set_ylim(0, 112); ax.set_ylabel('Share of alerts or sowings (%)')
ax.yaxis.grid(True, color=GRID, lw=0.5, zorder=1); ax.set_axisbelow(True)
ax.spines[['top', 'right']].set_visible(False)
ax.legend(frameon=False, loc='lower center', ncol=2, bbox_to_anchor=(0.5, 1.02))
save(fig, 'fig_conversion_rates')

# bias-correction check against the gauge (Sep-Oct 2025)
import importlib.util
spec = importlib.util.spec_from_file_location('wp', os.path.join(PIPE, 'weather_pipeline.py'))
wpm = importlib.util.module_from_spec(spec); spec.loader.exec_module(wpm)
site = wpm.Site()
sd = wpm.sensor_daily(site)
grid = wpm.openmeteo_archive(site, sd.index.min().date(), sd.index.max().date(), os.path.join(PIPE, 'cache'))
corr = wpm.Correction.load(os.path.join(DATA, 'archive_correction.json'))
cor = wpm.apply_correction(grid, corr)
j = sd.join(grid, rsuffix='_raw').join(cor[['maxt', 'mint', 'rh', 'rain']], rsuffix='_cor').dropna(subset=['maxt', 'maxt_raw'])
fig, axs = plt.subplots(1, 3, figsize=(7.1, 2.4))
for ax, v, lab in ((axs[0], 'maxt', 'Max. temperature (°C)'), (axs[1], 'rh', 'Relative humidity (%)')):
    lo = min(j[v].min(), j[f'{v}_raw'].min(), j[f'{v}_cor'].min()) - 1
    hi = max(j[v].max(), j[f'{v}_raw'].max(), j[f'{v}_cor'].max()) + 1
    ax.plot([lo, hi], [lo, hi], color=INK2, lw=0.6, zorder=1)
    ax.scatter(j[v], j[f'{v}_raw'], s=12, facecolors='white', edgecolors=INK2, linewidths=0.8, label='Open-Meteo, raw', zorder=2)
    ax.scatter(j[v], j[f'{v}_cor'], s=12, color=BLUE, label='Open-Meteo, corrected', zorder=3)
    ax.set_xlim(lo, hi); ax.set_ylim(lo, hi); ax.set_aspect('equal')
    ax.set_xlabel(f'Siaya sensor: {lab}'); ax.set_ylabel('Gridded value')
    ax.spines[['top', 'right']].set_visible(False)
ax = axs[2]
for col, c, lab, ls in (('rain', '#1baf7a', 'Siaya gauge', '-'), ('rain_raw', INK2, 'Open-Meteo, raw', '--'), ('rain_cor', BLUE, 'Open-Meteo, corrected', '-')):
    ax.plot(j.index, j[col].cumsum(), color=c, lw=1.6, ls=ls, label=lab)
ax.set_ylabel('Cumulative rainfall (mm)')
ax.xaxis.set_major_formatter(mdates.DateFormatter('%d %b'))
ax.xaxis.set_major_locator(mdates.DayLocator(bymonthday=[1, 15]))
plt.setp(ax.get_xticklabels(), rotation=30, ha='right')
ax.spines[['top', 'right']].set_visible(False)
h1, l1 = axs[0].get_legend_handles_labels()
h2, l2 = ax.get_legend_handles_labels()
fig.tight_layout(w_pad=1.5)
fig.legend(h1 + h2, l1 + l2, loc='lower center', ncol=5, frameon=False, bbox_to_anchor=(0.5, -0.1), fontsize=7.5)
save(fig, 'fig_bias_correction')
