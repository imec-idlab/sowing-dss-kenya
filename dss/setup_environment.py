# setup_environment.py

import os
import shutil
import sqlite3
from config import PATHS, WEATHER_PATHS, DB_PATHS

def setup_environment():
    print("Setting up Farmer Recommendation System - Iteration 4")
    
    # Create all required directories
    for path_name, path in PATHS.items():
        if path_name != 'base_files_dir':
            os.makedirs(path, exist_ok=True)
            print(f"Created: {path}")
    
    # Copy weather data from previous iteration
    source_actual = "/home/konyango/apsim_project/it3/data/weather_actual.csv"
    source_forecast = "/home/konyango/apsim_project/it3/data/weather_forecast.csv"
    
    if os.path.exists(source_actual):
        shutil.copy2(source_actual, WEATHER_PATHS['actual'])
        print(f"Copied actual weather data to: {WEATHER_PATHS['actual']}")
    else:
        print(f"WARNING: Source actual weather data not found: {source_actual}")
    
    if os.path.exists(source_forecast):
        shutil.copy2(source_forecast, WEATHER_PATHS['forecast'])
        print(f"Copied forecast data to: {WEATHER_PATHS['forecast']}")
    else:
        print(f"WARNING: Source forecast data not found: {source_forecast}")
    
    # Initialize databases
    init_databases()
    
    print("Setup completed successfully!")
    print("Next steps:")
    print("1. Verify APSIM Docker is running: docker ps")
    print("2. Run: cd /home/konyango/apsim_project/it4 && python3 main.py")
    print("3. Monitor logs: tail -f logs/simulation.log")

def init_databases():
    """Initialize all database tables - UPDATED schema"""
    # Initialize triggers database
    conn = sqlite3.connect(DB_PATHS['triggers_db'])
    cursor = conn.cursor()
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS simulation_state (
            id INTEGER PRIMARY KEY,
            current_date TEXT,
            simulation_running BOOLEAN DEFAULT 1,
            last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS sowing_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            condition_detected_date TEXT,
            predicted_sowing_date TEXT,
            actual_sowing_date TEXT,
            trigger_type TEXT,
            rain_amount INTEGER,
            rain_days INTEGER,
            status TEXT,
            verification_passed BOOLEAN,
            parent_alert_id INTEGER,
            event_sim_date TEXT,  -- NEW: Date from weather data when event was triggered
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS phenology_stages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sowing_alert_id INTEGER,
            check_date TEXT,
            detected_stage TEXT,
            grain_weight REAL,
            biomass REAL,
            days_after_sowing INTEGER,
            sms_sent BOOLEAN DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS triggers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            processed INTEGER DEFAULT 0
        )
    """)
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS crop_failures (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            alert_id INTEGER,
            failure_date TEXT,
            failure_stage TEXT,
            final_grain_weight REAL DEFAULT 0,
            failure_reason TEXT,
            sms_sent BOOLEAN DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (alert_id) REFERENCES sowing_alerts (id)
        )
    """)
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS crop_harvests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            alert_id INTEGER,
            harvest_date TEXT,
            final_grain_weight REAL,
            final_biomass REAL,
            sms_sent BOOLEAN DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (alert_id) REFERENCES sowing_alerts (id)
        )
    """)
    
    # Initialize with start date
    cursor.execute("SELECT COUNT(*) FROM simulation_state")
    if cursor.fetchone()[0] == 0:
        cursor.execute("INSERT INTO simulation_state (id, [current_date]) VALUES (1, '2023-01-01')")
        print("Initialized simulation state with start date: 2023-01-01")
    
    conn.commit()
    conn.close()
    print("Triggers database initialized")
    
    # Initialize APSIM outputs database
    conn = sqlite3.connect(DB_PATHS['apsim_outputs_db'])
    cursor = conn.cursor()
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS apsim_simulations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            alert_id INTEGER,
            simulation_name TEXT UNIQUE,
            sowing_date TEXT,
            simulation_date TEXT,
            status TEXT,
            output_file TEXT,
            met_file TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS phenology_data (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            simulation_id INTEGER,
            check_date TEXT,
            phenology_stage TEXT,
            stage_code INTEGER,
            grain_wt REAL,
            biomass REAL,
            lai REAL,
            soil_water REAL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (simulation_id) REFERENCES apsim_simulations (id)
        )
    """)
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS crop_failures (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            alert_id INTEGER,
            failure_date TEXT,
            failure_stage TEXT,
            final_grain_weight REAL,
            failure_reason TEXT,
            sms_sent BOOLEAN DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS crop_harvests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            alert_id INTEGER,
            harvest_date TEXT,
            final_grain_weight REAL,
            final_biomass REAL,
            sms_sent BOOLEAN DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    conn.commit()
    conn.close()
    print("APSIM outputs database initialized")

if __name__ == "__main__":
    setup_environment()