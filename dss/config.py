# config.py

import os
import os
import logging

# Define BASE_DIR for it4
BASE_DIR = "/home/konyango/apsim_project/it4"

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(os.path.join(BASE_DIR, "logs", "simulation.log")),
        logging.StreamHandler()
    ]
)

PATHS = {
    'base_dir': BASE_DIR,
    'data_dir': os.path.join(BASE_DIR, "data"),
    'logs_dir': os.path.join(BASE_DIR, "logs"), 
    'databases_dir': os.path.join(BASE_DIR, "databases"),
    'apsim_files_dir': os.path.join(BASE_DIR, "apsim_files"),
    'generated_met_dir': "/home/konyango/apsim_project/scenarios14",
    'base_files_dir': "/home/konyango/apsim_project/base_files14",
    'scenarios_dir': "/home/konyango/apsim_project/scenarios14"
}

DB_PATHS = {
    'triggers_db': os.path.join(PATHS['databases_dir'], 'triggers.db'),
    'apsim_outputs_db': os.path.join(PATHS['databases_dir'], 'apsim_outputs.db')
}

WEATHER_PATHS = {
    'actual': os.path.join(PATHS['data_dir'], 'weather_actual.csv'),
    'forecast': os.path.join(PATHS['data_dir'], 'weather_forecast.csv')
}

APSIM_CONFIG = {
    'docker_image': 'apsimx-cli',
    'base_template': os.path.join(PATHS['base_files_dir'], "maize_base.apsimx"),
    'scenarios_dir': PATHS['scenarios_dir'],
    'generated_met_dir': PATHS['generated_met_dir']
}

SMS_CONFIG = {
    'username': 'sandbox',
    'api_key': 'REDACTED',
    'test_phone': 'REDACTED',
    'max_retries': 3,
    'retry_delay': 2
}

SIMULATION_CONFIG = {
    'time_scale': 10,
    'start_date': '2023-01-01',
    'end_date': '2024-12-31',
    'forecast_window': 3,
    'retrigger_window': 5,
    'phenology_check_interval': 3
}

# Complete phenology stages mapping
PHENOLOGY_STAGES = {
    0: 'Sowing',
    1: 'Germination', 
    2: 'Emergence',
    3: 'Vegetative',
    4: 'FloralInitiation',
    5: 'FlagLeaf',
    6: 'Flowering',
    7: 'StartGrainFill',
    8: 'EndGrainFill',
    9: 'Maturity',
    10: 'HarvestRipe'
}

# SMS message templates for the new trigger conditions
SMS_TEMPLATES = {
    '32-34mm_2days': "Favorable sowing conditions expected in 2 days, prepare to sow on: {date}",
    '30-45mm_3days': "Favorable sowing conditions expected in 3 days, prepare to sow on: {date}",
    '40-52mm_4days': "Favorable sowing conditions expected in 1 day, prepare to sow on: {date}",
    '25-35mm_5days': "Favorable sowing conditions expected in 2 days, prepare to sow on: {date}",
    'sowing_confirmation': "Congratulations you can start sowing today.",
    'verification_failed': "DO NOT SOW TODAY - {date}. Rain conditions not met. Looking for new sowing date."
}