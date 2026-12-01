# IRIS360 fetcher

Pulls the Siaya node's readings from the IRIS360 public API (https://iris360.apidog.io/) into
`/var/lib/libelium/sensor_readings.db`, in the same row format as the old webhook receiver, so the weather
pipeline reads them unchanged. It replaces the forwarding connector that stopped on 27 October 2025.

## One-time setup (you do this; the password never leaves the server)

1. Copy the template and fill in the values:

       cp ~/apsim_project/iris360/iris360.env.example ~/.iris360.env
       nano ~/.iris360.env
       chmod 600 ~/.iris360.env

   - `IRIS360_BASE_URL`: the address of the IRIS360 API (ask Libelium if unsure; logins go through kc.iris360iot.com)
   - `IRIS360_USERNAME` / `IRIS360_PASSWORD`: the IRIS360 account
   - `IRIS360_TENANT` / `IRIS360_SCOPE`: shown in the IRIS360 web interface (scope is often `/`)

2. Check the account can see the nodes and connectors:

       cd ~/apsim_project/iris360 && ~/miniconda3/bin/python fetch_iris360.py discover

3. Try a fetch without writing, then the real one (the first run backfills from 27 October 2025 and
   backs the database up to `sensor_readings.db.before_iris360`):

       ~/miniconda3/bin/python fetch_iris360.py fetch --dry-run
       ~/miniconda3/bin/python fetch_iris360.py fetch

## Running

- cron runs `fetch` at 17 minutes past every hour and `status` every morning at 07:00; output goes to
  `logs/fetch.log`. Until `~/.iris360.env` exists, each run just logs "not configured".
- `status` lists the newest reading per series and marks a series QUIET after 6 hours without data.
- To add Kakamega, Trans-Nzoia or the battery/LTE readings, run `discover`, then add entries to `series.json`
  (device URN, measure id, and the webhook names: value_variable, variable_name, units).
- `test_fetch.py` runs the fetcher against a local mock of the API (15 checks).

## Files

| File | Purpose |
| --- | --- |
| `fetch_iris360.py` | the fetcher (fetch, status, discover) |
| `series.json` | the device/measure pairs to pull and how they map to the database |
| `iris360.env.example` | settings template, without secrets |
| `state.json` | what the last run received (written by the fetcher) |
| `~/.iris360.env`, `~/.iris360_token.json` | credentials and tokens, private to your account, outside this folder |
