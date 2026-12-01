"""End-to-end test of fetch_iris360.py against a local mock of the IRIS360 API. Run: python test_fetch.py"""
import base64
import datetime as dt
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
T0 = int(dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc).timestamp())
N_POINTS = 2500                     # 5-min readings per series -> needs three pages of 1000
CALLS = {'login': 0, 'refresh': 0, 'timeseries': 0, 'forbid_once': True}


def jwt(exp):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip('=')
    return f"{enc({'alg': 'none'})}.{enc({'exp': exp})}.sig"


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])) or b'null')
        if self.path == '/api/public/v1/login':
            CALLS['login'] += 1
            assert body['username'] == 'user@example.org' and body['password'] == 'secret'
            return self._send(200, {'id': 1, 'token': jwt(int(time.time()) + 30), 'refreshToken': 'r1'})  # expires soon
        if self.path == '/api/public/v1/refresh-token':
            CALLS['refresh'] += 1
            assert body['refreshToken'] in ('r1', 'r2')
            return self._send(200, {'token': jwt(int(time.time()) + 3600), 'refreshToken': 'r2'})
        if self.path == '/api/public/v1/timeseries':
            CALLS['timeseries'] += 1
            if not self.headers.get('Authorization', '').startswith('Bearer '):
                return self._send(401, {'error': 'no token'})
            if CALLS['forbid_once']:                 # first data call is rejected: client must log in again
                CALLS['forbid_once'] = False
                return self._send(403, {'error': 'expired'})
            out = []
            for q in body:
                o = q['options']
                assert o['tenant'] == 'testtenant' and o['scope'] == '/' and o['order'] == 'asc'
                start = dt.datetime.fromisoformat(o['start_date'].replace('Z', '+00:00')).timestamp()
                end = dt.datetime.fromisoformat(o['end_date'].replace('Z', '+00:00')).timestamp()
                series = []
                for dev in q['device_ids']:
                    for mid in q['measure_ids']:
                        if mid == 'r_missing':
                            continue
                        vals = [{'timestamp': dt.datetime.fromtimestamp(T0 + 300 * i, dt.timezone.utc).isoformat().replace('+00:00', 'Z'),
                                 'value': round(20 + (i % 50) * 0.1, 2) if mid != 'r_31_pre' else 0.28 * (i % 3 == 0)}
                                for i in range(N_POINTS) if start <= T0 + 300 * i <= end][:o['limit']]
                        series.append({'device_id': dev, 'measure_id': mid, 'values': vals})
                out.append({'time_series': series, 'options': o})
            return self._send(200, out)
        self._send(404, {'error': 'not found'})


def main():
    srv = HTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    tmp = tempfile.mkdtemp()
    env_file, db = os.path.join(tmp, 'iris.env'), os.path.join(tmp, 'sensor.db')
    with open(env_file, 'w') as f:
        f.write(f'IRIS360_BASE_URL=http://127.0.0.1:{srv.server_port}\nIRIS360_USERNAME=user@example.org\n'
                'IRIS360_PASSWORD=secret\nIRIS360_TENANT=testtenant\nIRIS360_SCOPE=/\n')
    os.chmod(env_file, 0o600)
    con = sqlite3.connect(db)
    con.execute('''CREATE TABLE sensor_readings (id INTEGER PRIMARY KEY AUTOINCREMENT, device_serial TEXT NOT NULL,
                   value_variable TEXT, variable_name TEXT NOT NULL, value_measure REAL NOT NULL, value_units TEXT,
                   probe_serial TEXT, timestamp INTEGER NOT NULL, received_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                   raw_data TEXT, client_ip TEXT, http_status INTEGER)''')
    # an existing webhook row at the 10th reading: fetching must continue after it, not duplicate it
    con.execute("INSERT INTO sensor_readings (device_serial,value_variable,variable_name,value_measure,value_units,timestamp) "
                "VALUES ('NODE','ATMOS14','temperature',20.9,'celsius',?)", (T0 + 300 * 9,))
    con.commit(); con.close()
    series = [{'device_id': 'urn:ngsi-ld:ATMOS14:NODE:P1', 'measure_id': 'r_8_tmp', 'device_serial': 'NODE', 'value_variable': 'ATMOS14',
               'variable_name': 'temperature', 'value_units': 'celsius', 'probe_serial': 'P1', 'start': '2025-12-01T00:00:00Z'},
              {'device_id': 'urn:ngsi-ld:WS3000:NODE:P2', 'measure_id': 'r_31_pre', 'device_serial': 'NODE', 'value_variable': 'WS3000',
               'variable_name': 'precipitation', 'value_units': 'l/m2', 'probe_serial': 'P2', 'start': '2025-12-01T00:00:00Z'},
              {'device_id': 'urn:ngsi-ld:WS3000:NODE:P2', 'measure_id': 'r_missing', 'device_serial': 'NODE', 'value_variable': 'WS3000',
               'variable_name': 'nothing', 'value_units': '-', 'probe_serial': 'P2', 'start': '2025-12-01T00:00:00Z'}]
    sfile = os.path.join(tmp, 'series.json')
    json.dump(series, open(sfile, 'w'))
    home = os.path.join(tmp, 'home'); os.makedirs(home)
    work = os.path.join(tmp, 'app'); os.makedirs(work)
    import shutil
    shutil.copy(os.path.join(HERE, 'fetch_iris360.py'), work)
    env = dict(os.environ, IRIS360_ENV=env_file, SENSOR_DB=db, IRIS360_SERIES=sfile, HOME=home)
    run = lambda *a: subprocess.run([sys.executable, os.path.join(work, 'fetch_iris360.py'), *a], env=env,
                                    capture_output=True, text=True)

    r1 = run('fetch'); print(r1.stderr[-1500:])
    con = sqlite3.connect(db)
    n_t = con.execute("SELECT COUNT(*) FROM sensor_readings WHERE variable_name='temperature'").fetchone()[0]
    n_p = con.execute("SELECT COUNT(*) FROM sensor_readings WHERE variable_name='precipitation'").fetchone()[0]
    dup = con.execute("SELECT COUNT(*) FROM (SELECT timestamp FROM sensor_readings GROUP BY variable_name, timestamp HAVING COUNT(*)>1)").fetchone()[0]
    row = con.execute("SELECT device_serial,value_variable,variable_name,value_units,probe_serial,client_ip,http_status,raw_data "
                      "FROM sensor_readings WHERE client_ip='iris360-api' LIMIT 1").fetchone()
    first_new = con.execute("SELECT MIN(timestamp) FROM sensor_readings WHERE variable_name='temperature' AND client_ip='iris360-api'").fetchone()[0]
    con.close()
    tok = os.path.join(home, '.iris360_token.json')
    checks = {
        'exit code 0': r1.returncode == 0,
        'temperature: 1 old + 2490 new rows (continues after stored reading)': n_t == 1 + (N_POINTS - 10),
        'precipitation: all 2500 rows (no stored rows, starts at series start)': n_p == N_POINTS,
        'first new temperature row is the 11th reading': first_new == T0 + 300 * 10,
        'no duplicate timestamps': dup == 0,
        'webhook-compatible row format': row[:7] == ('NODE', 'ATMOS14', 'temperature', 'celsius', 'P1', 'iris360-api', 200),
        'raw_data records the IRIS360 source': json.loads(row[7])['source'] == 'iris360',
        'logged in again after 403': CALLS['login'] >= 2,
        'short-lived token was refreshed': CALLS['refresh'] >= 1,
        'paged requests (>= 3 pages per series)': CALLS['timeseries'] >= 7,
        'token file is private (600)': oct(os.stat(tok).st_mode & 0o777) == '0o600',
        'database backup made before writing': os.path.exists(db + '.before_iris360'),
    }
    r2 = run('fetch')
    con = sqlite3.connect(db)
    total2 = con.execute('SELECT COUNT(*) FROM sensor_readings').fetchone()[0]
    con.close()
    checks['second run adds nothing'] = r2.returncode == 0 and total2 == n_t + n_p
    r3 = run('status')
    checks['status flags quiet series (data is from January 2026)'] = r3.returncode == 2 and 'QUIET' in r3.stdout
    os.remove(env_file)
    r4 = run('fetch')
    checks['missing settings file: exits 3 without traceback'] = r4.returncode == 3 and 'Traceback' not in r4.stderr
    for k, v in checks.items():
        print(('PASS ' if v else 'FAIL ') + k)
    srv.shutdown()
    sys.exit(0 if all(checks.values()) else 1)


if __name__ == '__main__':
    main()
