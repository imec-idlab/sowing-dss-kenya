# config.py
#
# All machine-specific values come from environment variables (or a local .env
# file next to this script).  Nothing secret is stored in this file.

import os
import logging

BASE_DIR = os.environ.get('SOWING_BASE_DIR', os.path.dirname(os.path.abspath(__file__)))


def _load_dotenv(path):
    """Minimal .env loader (KEY=VALUE lines) so no extra dependency is needed."""
    if os.path.exists(path):
        with open(path) as fh:
            for line in fh:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    k, v = line.split('=', 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv(os.path.join(BASE_DIR, '.env'))


def _env_path(name, default):
    value = os.environ.get(name, default)
    return value if os.path.isabs(value) else os.path.join(BASE_DIR, value)


PATHS = {
    'base_dir': BASE_DIR,
    'data_dir': os.path.join(BASE_DIR, "data"),
    'logs_dir': os.path.join(BASE_DIR, "logs"),
    'databases_dir': os.path.join(BASE_DIR, "databases"),
    'apsim_files_dir': os.path.join(BASE_DIR, "apsim_files"),
    # APSIM working directory (met files, .apsimx files and APSIM output .db files)
    'scenarios_dir': _env_path('SOWING_SCENARIOS_DIR', 'scenarios'),
    'generated_met_dir': _env_path('SOWING_SCENARIOS_DIR', 'scenarios'),
    # Folder holding the APSIM base template (maize_base.apsimx)
    'base_files_dir': _env_path('SOWING_BASE_FILES_DIR', 'apsim_files'),
}

os.makedirs(PATHS['logs_dir'], exist_ok=True)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(os.path.join(PATHS['logs_dir'], "simulation.log")),
        logging.StreamHandler()
    ]
)

DB_PATHS = {
    'triggers_db': os.path.join(PATHS['databases_dir'], 'triggers.db'),
    'apsim_outputs_db': os.path.join(PATHS['databases_dir'], 'apsim_outputs.db')
}

WEATHER_PATHS = {
    'actual': _env_path('SOWING_WEATHER_ACTUAL', 'data/weather_actual.csv'),
    'forecast': _env_path('SOWING_WEATHER_FORECAST', 'data/weather_forecast.csv'),
}

APSIM_CONFIG = {
    'docker_image': 'apsimx-cli',
    'base_template': os.path.join(PATHS['base_files_dir'], "maize_base.apsimx"),
    'scenarios_dir': PATHS['scenarios_dir'],
    'generated_met_dir': PATHS['generated_met_dir']
}

# Africa's Talking.  SMS_MODE=live sends real messages; SMS_MODE=simulate (default)
# only logs them and marks them as processed, which is what batch experiments use.
SMS_CONFIG = {
    'mode': os.environ.get('SMS_MODE', 'simulate').lower(),
    'username': os.environ.get('AT_USERNAME', 'sandbox'),
    'api_key': os.environ.get('AT_API_KEY', ''),
    'test_phone': os.environ.get('AT_PHONE', ''),
    'max_retries': 3,
    'retry_delay': 2
}

SIMULATION_CONFIG = {
    'time_scale': 10,                      # seconds per simulated day in real-time mode
    'start_date': os.environ.get('SIM_START_DATE', '2023-01-01'),
    'end_date': os.environ.get('SIM_END_DATE', '2024-12-31'),
    # 'hybrid' = multi-day rainfall envelopes (paper method)
    # 'daily'  = single-threshold daily rule (paper baseline)
    'trigger_strategy': os.environ.get('TRIGGER_STRATEGY', 'hybrid').lower(),
    # Hybrid envelopes: 'recalibrated' (default, Dec 2026 trigger search), 'published'
    # (AfricaTEK 2026 values, reproduces the v2 decision logs) or '2:LO-HI,3:LO-HI,4:LO-HI,5:LO-HI'
    'hybrid_envelopes': os.environ.get('HYBRID_ENVELOPES', 'recalibrated'),
    # Only one open sowing recommendation at a time (no new alert while another
    # alert is pending verification or a crop is growing).  Applied to both strategies.
    'one_active_alert': os.environ.get('ONE_ACTIVE_ALERT', '1') == '1',
    # Forecast bias correction for both strategies: 'none', 'static:K' or 'rolling:N'
    'forecast_bias': os.environ.get('FORECAST_BIAS', 'none'),
    # Planting windows for both strategies, e.g. "02-15:04-30,09-01:11-30" (MM-DD:MM-DD,...).
    # Sowing dates outside every window are ignored. Empty = no restriction (default).
    'planting_windows': os.environ.get('PLANTING_WINDOWS', ''),
    # Last day on which new sowing alerts may be issued (simulation can continue so crops finish).
    'alert_end_date': os.environ.get('ALERT_END_DATE', ''),
    # Site location written to the APSIM weather files (Siaya node, South Alego)
    'site_latitude': float(os.environ.get('SITE_LAT', '0.0187')),
    'site_longitude': float(os.environ.get('SITE_LON', '34.3238')),
    'hybrid_lookahead_days': 5,            # forecast days scanned for the primary envelopes
    'daily_lookahead_days': 3,             # forecast days scanned by the daily rule
    'phenology_check_interval': 3,
    'max_crop_days': 150,                  # safety net: free the field if no harvest is detected
    'apsim_spinup_days': 90,               # APSIM starts this many days before sowing (soil water history)
    'emergence_deadline_days': 21,         # no emergence by then = crop failure (false onset)
    'min_harvest_t_ha': 1.0,               # harvest below this yield counts as a failed season
}

# Complete phenology stages mapping
# APSIM Next Gen maize phenology: integer part of [Maize].Phenology.Stage
PHENOLOGY_STAGES = {
    0: 'NotSown',
    1: 'Sowing',
    2: 'Germination',
    3: 'Emergence',
    4: 'EndJuvenile',
    5: 'FloralInitiation',
    6: 'FlagLeaf',
    7: 'Flowering',
    8: 'StartGrainFill',
    9: 'EndGrainFill',
    10: 'Maturity',
    11: 'HarvestRipe'
}

SMS_TEMPLATES = {
    # hybrid: '<min>-<max>mm_<days>days' for the envelopes in use (added below)
    # daily baseline
    '18mm_2days': "Favorable sowing conditions expected, prepare to sow on: {date}",
    '10mm_3days': "Favorable sowing conditions expected, prepare to sow on: {date}",
    '5mm_5days': "Favorable sowing conditions expected, prepare to sow on: {date}",
    'sowing_confirmation': "Congratulations you can start sowing today.",
    'verification_failed': "DO NOT SOW TODAY - {date}. Rain conditions not met. Looking for new sowing date.",
}


def _hybrid_templates(primary, fallback):
    """Message for every hybrid envelope in use: primary (2, 3 days) and fallback (4, 5 days)."""
    for name in primary:
        SMS_TEMPLATES.setdefault(name, "Favorable sowing conditions expected, prepare to sow on: {date}")
    for name in fallback:
        SMS_TEMPLATES.setdefault(name, "New opportunity: favorable sowing conditions expected, prepare to sow on: {date}")
