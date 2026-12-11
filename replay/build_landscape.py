"""Yield landscape: one APSIM maize simulation per possible sowing date.

Step 3 of the replay (needs Docker image `apsimx-cli`; run with run_landscape.sh, about a day on 20 cores).
The resulting table is already in data/landscape_agera5.csv, so steps 3-4 are only needed to rebuild it.

For every year 1991-2025 and both seasons, maize (same template, cultivar and population as the DSS)
is sown on each day of the season's sowing range. All simulations of one season start on the same day
(1 January for the long rains, 1 July for the short rains), so they share the soil-water history up to
their sowing day. Output: one .apsimx per season in ./sims (or REPLAY_SIMS), run by run_landscape.sh.
"""
import copy
import json
import os
import shutil

import common as C
from datetime import date, timedelta

TEMPLATE = os.path.join(C.REPO, 'dss', 'apsim_files', 'maize_base.apsimx')
MET_SRC = os.path.join(C.WEATHER, 'siaya_weather.met')          # made by make_weather.py
OUT = C.SIMS
YEARS = range(1991, 2026)
SEASONS = {  # name: (clock start month-day, first sowing, last sowing)
    'LR': ((1, 1), (2, 1), (5, 31)),
    'SR': ((7, 1), (8, 15), (11, 30)),
}

SOW_CODE = '''using System;
using Models.Core;
using Models.PMF;
using Models.Climate;

namespace Models
{
    [Serializable]
    public class Script : Model
    {
        [Link] private Plant Maize;
        [Link] private Clock Clock;
        [Description("Sowing date (yyyy-MM-dd)")] public string SowDate { get; set; }
        public int EmergeDAS { get; set; } = -1;
        public int DAS { get; set; } = -1;
        private bool sown = false;

        [EventSubscribe("DoManagement")]
        private void OnDoManagement(object sender, EventArgs e)
        {
            if (!sown && Clock.Today.ToString("yyyy-MM-dd") == SowDate)
            {
                Maize.Sow(population: 4.0, cultivar: "Makueni", depth: 50.0, rowSpacing: 750.0);
                sown = true;
            }
            if (sown)
            {
                DAS = (Clock.Today - DateTime.Parse(SowDate)).Days;
                if (EmergeDAS < 0 && Maize.IsAlive && Maize.Phenology.Stage >= 3.0)
                    EmergeDAS = DAS;
            }
        }
    }
}
'''

REPORT_VARS = ['[Clock].Today', '[Sowing].Script.SowDate', '[Sowing].Script.EmergeDAS', '[Sowing].Script.DAS',
               '[Maize].Grain.Total.Wt*10 as Yield', '[Maize].AboveGround.Wt*10 as Biomass',
               '[Maize].Phenology.Stage as Stage']


def find(node, typ):
    if node.get('$type', '').startswith(typ):
        return node
    for c in node.get('Children', []):
        r = find(c, typ)
        if r:
            return r
    return None


def main():
    os.makedirs(OUT, exist_ok=True)
    shutil.copy(MET_SRC, os.path.join(OUT, 'siaya.met'))
    root = json.load(open(TEMPLATE))
    base = find(root, 'Models.Core.Simulation,')
    datastore = find(root, 'Models.Storage.DataStore,')
    n = 0
    for y in YEARS:
        for s, ((cm, cd), (fm, fd), (lm, ld)) in SEASONS.items():
            sims = []
            d, last = date(y, fm, fd), date(y, lm, ld)
            start = date(y, cm, cd)
            end = date(y + 1, 6, 30) if s == 'SR' else date(y, 12, 31)
            while d <= last:
                sim = copy.deepcopy(base)
                sim['Name'] = f'{s}_{d.isoformat()}'
                kids = [c for c in sim['Children'] if c.get('$type', '').split(',')[0] not in ('Models.Graph',)]
                sim['Children'] = kids
                clock = find(sim, 'Models.Clock,')
                clock['Start'], clock['End'] = f'{start}T00:00:00', f'{end}T00:00:00'
                find(sim, 'Models.Climate.Weather,')['FileName'] = 'siaya.met'
                zone = find(sim, 'Models.Core.Zone,')
                zone['Children'] = [c for c in zone['Children'] if c.get('Name') != 'Sowing']
                rep = find(zone, 'Models.Report,')
                rep['VariableNames'] = REPORT_VARS
                rep['EventNames'] = ['[Maize].Harvesting', '[Clock].EndOfSimulation']
                zone['Children'].append({
                    '$type': 'Models.Manager, Models', 'Name': 'Sowing',
                    'CodeArray': SOW_CODE.split('\n'),
                    'Parameters': [{'Key': 'SowDate', 'Value': d.isoformat()}],
                    'Enabled': True, 'ReadOnly': False, 'Children': []})
                sims.append(sim)
                d += timedelta(days=1)
            out = copy.deepcopy(root)
            out['Children'] = sims + [copy.deepcopy(datastore)]
            json.dump(out, open(os.path.join(OUT, f'{s}_{y}.apsimx'), 'w'))
            n += len(sims)
    print(f'{n} simulations in {len(YEARS) * len(SEASONS)} files')


if __name__ == '__main__':
    main()
