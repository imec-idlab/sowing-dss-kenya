#!/usr/bin/env python3
"""Pull Libelium sensor readings from the IRIS360 public API into the sensor database.

The rows are written in the same format as the old webhook receiver (table sensor_readings), so the
weather pipeline reads them unchanged.

Commands
  fetch      pull new readings for every series in series.json (default command; run hourly by cron)
  discover   list the entities, devices and out-connectors the account can see (to add more series)
  status     show the newest stored reading per series and flag series that have gone quiet

Configuration (never stored in this folder or in git)
  ~/.iris360.env            IRIS360_BASE_URL, IRIS360_USERNAME, IRIS360_PASSWORD, IRIS360_TENANT, IRIS360_SCOPE
                            (create it yourself, then: chmod 600 ~/.iris360.env)
  ~/.iris360_token.json     access and refresh tokens, written by this script with mode 600
Environment overrides: IRIS360_ENV, SENSOR_DB, IRIS360_SERIES.

API reference: https://iris360.apidog.io/ (POST /api/public/v1/login, /refresh-token, /timeseries,
/entities/paginate, /devices/paginate, /connectors/out/paginate).
"""
import argparse
import base64
import datetime as dt
import json
import logging
import os
import shutil
import sqlite3
import stat
import sys
import time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ENV_FILE = os.path.expanduser(os.environ.get('IRIS360_ENV', '~/.iris360.env'))
TOKEN_FILE = os.path.expanduser('~/.iris360_token.json')
SERIES_FILE = os.environ.get('IRIS360_SERIES', os.path.join(HERE, 'series.json'))
STATE_FILE = os.path.join(HERE, 'state.json')
SENSOR_DB = os.environ.get('SENSOR_DB', '/var/lib/libelium/sensor_readings.db')
PAGE_LIMIT = 1000           # readings per device/measure per request
QUIET_HOURS = 6             # a series with no reading for this long is reported as quiet
TIMEOUT = 60
log = logging.getLogger('iris360')


class ConfigError(Exception):
    pass


# --------------------------------------------------------------------------- configuration
def load_env(path=ENV_FILE):
    if not os.path.exists(path):
        raise ConfigError(f'{path} not found: create it from iris360.env.example and chmod 600 it')
    mode = os.stat(path).st_mode
    if mode & (stat.S_IRGRP | stat.S_IROTH):
        log.warning('%s is readable by other users; run: chmod 600 %s', path, path)
    cfg = {}
    with open(path, encoding='utf8') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            k, v = line.split('=', 1)
            cfg[k.strip()] = v.strip().strip('"').strip("'")
    missing = [k for k in ('IRIS360_BASE_URL', 'IRIS360_USERNAME', 'IRIS360_PASSWORD', 'IRIS360_TENANT', 'IRIS360_SCOPE')
               if not cfg.get(k)]
    if missing:
        raise ConfigError(f'missing in {path}: {", ".join(missing)}')
    cfg['IRIS360_BASE_URL'] = cfg['IRIS360_BASE_URL'].rstrip('/')
    return cfg


def load_json(path, default):
    try:
        with open(path, encoding='utf8') as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save_json(path, obj, private=False):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf8') as f:
        json.dump(obj, f, indent=1)
    if private:
        os.chmod(tmp, 0o600)
    os.replace(tmp, path)


# --------------------------------------------------------------------------- authentication
def jwt_exp(token):
    """Expiry (unix seconds) from a JWT payload, without verifying it; 0 if unreadable."""
    try:
        payload = token.split('.')[1]
        payload += '=' * (-len(payload) % 4)
        return int(json.loads(base64.urlsafe_b64decode(payload)).get('exp', 0))
    except Exception:
        return 0


class Client:
    def __init__(self, cfg, session=None):
        self.cfg = cfg
        self.base = cfg['IRIS360_BASE_URL']
        self.s = session or requests.Session()
        self.tok = load_json(TOKEN_FILE, {})

    def _store(self, data):
        self.tok = {'token': data['token'], 'refreshToken': data.get('refreshToken', self.tok.get('refreshToken')),
                    'base': self.base}
        save_json(TOKEN_FILE, self.tok, private=True)

    def login(self):
        r = self.s.post(f'{self.base}/api/public/v1/login', timeout=TIMEOUT,
                        json={'username': self.cfg['IRIS360_USERNAME'], 'password': self.cfg['IRIS360_PASSWORD']})
        r.raise_for_status()
        self._store(r.json())
        log.info('logged in')

    def refresh(self):
        r = self.s.post(f'{self.base}/api/public/v1/refresh-token', timeout=TIMEOUT,
                        json={'refreshToken': self.tok['refreshToken']})
        r.raise_for_status()
        self._store(r.json())
        log.info('token refreshed')

    def ensure_token(self):
        if self.tok.get('base') != self.base or not self.tok.get('token'):
            return self.login()
        if jwt_exp(self.tok['token']) - time.time() > 60:
            return
        try:
            self.refresh()
        except Exception as e:
            log.info('refresh failed (%s); logging in again', e)
            self.login()

    def post(self, path, body):
        """POST with the bearer token; one retry after re-login on 401/403."""
        for attempt in (1, 2):
            self.ensure_token()
            r = self.s.post(f'{self.base}{path}', json=body, timeout=TIMEOUT,
                            headers={'Authorization': f'Bearer {self.tok["token"]}'})
            if r.status_code in (401, 403) and attempt == 1:
                log.info('%s returned %s; logging in again', path, r.status_code)
                self.login()
                continue
            r.raise_for_status()
            return r.json()


# --------------------------------------------------------------------------- time series
def iso(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')


def parse_ts(s):
    return int(dt.datetime.fromisoformat(s.replace('Z', '+00:00')).timestamp())


def fetch_series(client, series, since_ts, until_ts):
    """All readings of one device/measure pair after since_ts, oldest first, paging by start_date."""
    out, start = [], since_ts + 1
    while True:
        body = [{'device_ids': [series['device_id']], 'measure_ids': [series['measure_id']],
                 'options': {'query_id': series['measure_id'], 'order': 'asc', 'start_date': iso(start),
                             'end_date': iso(until_ts), 'limit': PAGE_LIMIT,
                             'tenant': client.cfg['IRIS360_TENANT'], 'scope': client.cfg['IRIS360_SCOPE']}}]
        resp = client.post('/api/public/v1/timeseries', body)
        if isinstance(resp, dict) and resp.get('error'):
            raise RuntimeError(f"{series['measure_id']}: {resp['error']}")
        values = []
        for block in resp or []:
            for ts in block.get('time_series', []):
                if ts.get('device_id') == series['device_id'] and ts.get('measure_id') == series['measure_id']:
                    values += ts.get('values', [])
        page = sorted((parse_ts(v['timestamp']), v['value']) for v in values if v.get('value') is not None)
        page = [p for p in page if p[0] >= start]
        out += page
        if len(values) < PAGE_LIMIT or not page:
            return out
        start = page[-1][0] + 1


def store(con, series, points):
    """Insert readings that are not already stored for this series; returns the number inserted."""
    if not points:
        return 0
    key = (series['device_serial'], series['value_variable'], series['variable_name'])
    lo, hi = points[0][0], points[-1][0]
    have = {r[0] for r in con.execute(
        'SELECT timestamp FROM sensor_readings WHERE device_serial=? AND value_variable=? AND variable_name=? '
        'AND timestamp BETWEEN ? AND ?', key + (lo, hi))}
    rows = []
    for ts, value in points:
        if ts in have:
            continue
        try:
            v = float(value)
        except (TypeError, ValueError):
            continue
        raw = json.dumps({'source': 'iris360', 'device_id': series['device_id'], 'measure_id': series['measure_id'],
                          'timestamp': iso(ts), 'value': value})
        rows.append(key + (v, series['value_units'], series.get('probe_serial'), ts, raw, 'iris360-api', 200))
        have.add(ts)
    con.executemany('INSERT INTO sensor_readings (device_serial, value_variable, variable_name, value_measure, '
                    'value_units, probe_serial, timestamp, raw_data, client_ip, http_status) '
                    'VALUES (?,?,?,?,?,?,?,?,?,?)', rows)
    return len(rows)


def last_stored(con, series):
    r = con.execute('SELECT MAX(timestamp) FROM sensor_readings WHERE device_serial=? AND value_variable=? '
                    'AND variable_name=?', (series['device_serial'], series['value_variable'], series['variable_name'])).fetchone()
    return r[0]


def backup_once(db):
    """Copy the database once before the first write by this script."""
    marker = os.path.join(HERE, '.backup_done')
    if os.path.exists(marker) or not os.path.exists(db):
        return
    dst = db + '.before_iris360'
    src = sqlite3.connect(db)
    bak = sqlite3.connect(dst)
    src.backup(bak)
    bak.close()
    src.close()
    open(marker, 'w').write(dst + '\n')
    log.info('database backed up to %s', dst)


# --------------------------------------------------------------------------- commands
def cmd_fetch(args):
    cfg = load_env()
    client = Client(cfg)
    series_list = load_json(SERIES_FILE, [])
    state = load_json(STATE_FILE, {})
    until = int(time.time())
    if not args.dry_run:
        backup_once(SENSOR_DB)
    con = sqlite3.connect(SENSOR_DB, timeout=60)
    total, failures = 0, 0
    for s in series_list:
        name = f"{s['value_variable']}/{s['variable_name']}"
        try:
            since = parse_ts(args.since) - 1 if args.since else (last_stored(con, s) or parse_ts(s.get('start', '2025-09-01T00:00:00Z')))
            pts = fetch_series(client, s, since, until)
            n = 0 if args.dry_run else store(con, s, pts)
            con.commit()
            state[name] = {'checked': iso(until), 'received': len(pts), 'inserted': n,
                           'newest': iso(pts[-1][0]) if pts else state.get(name, {}).get('newest')}
            total += n
            log.info('%s: %d readings from the API, %d new%s', name, len(pts), n, ' (dry run)' if args.dry_run else '')
        except Exception as e:
            failures += 1
            log.error('%s: %s', name, e)
    con.close()
    if not args.dry_run:
        save_json(STATE_FILE, state)
    log.info('done: %d new readings, %d series failed', total, failures)
    return 1 if failures else 0


def cmd_status(args):
    series_list = load_json(SERIES_FILE, [])
    con = sqlite3.connect(f'file:{SENSOR_DB}?mode=ro', uri=True)
    now, quiet = time.time(), 0
    for s in series_list:
        ts = last_stored(con, s)
        age = (now - ts) / 3600 if ts else float('inf')
        flag = 'QUIET' if age > QUIET_HOURS else 'ok'
        quiet += flag == 'QUIET'
        newest = iso(ts) if ts else 'never'
        print(f"{flag:5s} {s['value_variable']:8s} {s['variable_name']:16s} newest {newest}  ({age:.1f} h ago)")
    return 2 if quiet else 0


def cmd_discover(args):
    cfg = load_env()
    client = Client(cfg)
    t, sc = cfg['IRIS360_TENANT'], cfg['IRIS360_SCOPE']
    page = 0
    print('ENTITIES (urn, datamodel)')
    while True:
        r = client.post('/api/public/v1/entities/paginate', {'paginationSize': 100, 'page': page, 'orderBy': 'entities.urn',
                                                             'orderDirection': False, 'tenant': t, 'scope': sc})
        for e in r.get('rows', []):
            print(f"  {e.get('urn')}  {e.get('datamodel')}")
        page += 1
        if page * 100 >= r.get('count', 0) or not r.get('rows'):
            break
    r = client.post('/api/public/v1/devices/paginate', {'paginationSize': 100, 'page': 0, 'orderBy': 'devices.serial',
                                                        'orderDirection': False})
    print('DEVICES (serial, name, subscribed until)')
    for d in r.get('rows', []):
        print(f"  {d.get('serial')}  {d.get('name')}  {d.get('subscribed_until')}")
    r = client.post('/api/public/v1/connectors/out/paginate', {'paginationSize': 100, 'page': 0, 'orderBy': 'name',
                                                               'orderDirection': False, 'search': ''})
    print('OUT CONNECTORS (name, type, status, last connection)')
    for c in r.get('rows', []):
        print(f"  {c.get('name')}  {c.get('type')}  {c.get('status')}  {c.get('last_connection')}")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('command', nargs='?', default='fetch', choices=['fetch', 'status', 'discover'])
    p.add_argument('--since', help='re-fetch from this ISO time instead of the newest stored reading')
    p.add_argument('--dry-run', action='store_true', help='fetch but do not write to the database')
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    try:
        return {'fetch': cmd_fetch, 'status': cmd_status, 'discover': cmd_discover}[args.command](args)
    except ConfigError as e:
        log.warning('not configured: %s', e)
        return 3


if __name__ == '__main__':
    sys.exit(main())
