# simulation_controller.py

import sqlite3
import pandas as pd
import time
import schedule
import os
from datetime import datetime, timedelta
import logging
from config import PATHS, DB_PATHS, WEATHER_PATHS, SIMULATION_CONFIG

logger = logging.getLogger(__name__)

class SimulationController:
    def __init__(self):
        self.setup_directories()
        self.setup_databases()
        self.force_reset_simulation_state()
        self.current_sim_date = None
        self.sim_start = datetime.strptime(SIMULATION_CONFIG['start_date'], '%Y-%m-%d').date()
        self.sim_end = datetime.strptime(SIMULATION_CONFIG['end_date'], '%Y-%m-%d').date()
        self.simulation_speed = SIMULATION_CONFIG['time_scale']
    
    def setup_directories(self):
        """Create all necessary directories"""
        for path_name, path in PATHS.items():
            if path_name != 'base_files_dir':
                os.makedirs(path, exist_ok=True)
        logger.info("All directories setup complete")
    
    def get_db_connection(self):
        """Get database connection with retry logic"""
        max_retries = 5
        for attempt in range(max_retries):
            try:
                conn = sqlite3.connect(DB_PATHS['triggers_db'], timeout=30.0)
                conn.execute("PRAGMA busy_timeout = 30000")
                conn.execute("PRAGMA journal_mode = WAL")
                return conn
            except sqlite3.OperationalError as e:
                if "database is locked" in str(e) and attempt < max_retries - 1:
                    time.sleep(0.5)
                else:
                    raise e
        return None
    
    def setup_databases(self):
        """Initialize database tables"""
        with self.get_db_connection() as conn:
            cursor = conn.cursor()
            
            # Create simulation_state table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS simulation_state (
                    id INTEGER PRIMARY KEY,
                    current_date TEXT,
                    simulation_running BOOLEAN DEFAULT 1,
                    last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            
            # Create sowing_alerts table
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
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            
            # Create phenology_stages table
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
            
            # Create triggers table for SMS
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS triggers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    processed INTEGER DEFAULT 0
                )
            """)
            
            # Create crop_failures table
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
            
            # Create crop_harvests table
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
            
            # Columns added after iteration 4 (verification outcome + strategy)
            cursor.execute("PRAGMA table_info(sowing_alerts)")
            existing = {row[1] for row in cursor.fetchall()}
            for col, coltype in [('event_sim_date', 'TEXT'), ('stage', 'TEXT'), ('strategy', 'TEXT'),
                                 ('failure_reason', 'TEXT'), ('observed_rain', 'REAL')]:
                if col not in existing:
                    cursor.execute(f"ALTER TABLE sowing_alerts ADD COLUMN {col} {coltype}")
            
            conn.commit()
        
        logger.info("Databases setup completed")
    
    def force_reset_simulation_state(self):
        """Reset the run: clear all alerts, APSIM outputs and APSIM working files"""
        start = SIMULATION_CONFIG['start_date']
        with self.get_db_connection() as conn:
            cursor = conn.cursor()
            
            cursor.execute("DELETE FROM simulation_state")
            cursor.execute("INSERT INTO simulation_state (id, [current_date]) VALUES (1, ?)", (start,))
            cursor.execute("DELETE FROM sqlite_sequence")
            
            cursor.execute("DELETE FROM sowing_alerts")
            cursor.execute("DELETE FROM phenology_stages")
            cursor.execute("DELETE FROM triggers")
            cursor.execute("DELETE FROM crop_failures")
            cursor.execute("DELETE FROM crop_harvests")
            
            conn.commit()
        
        # APSIM outputs from a previous run would otherwise be mixed into this one
        if os.path.exists(DB_PATHS['apsim_outputs_db']):
            os.remove(DB_PATHS['apsim_outputs_db'])
        scen = PATHS['scenarios_dir']
        if os.path.isdir(scen):
            for name in os.listdir(scen):
                if name.startswith(('alert_', 'phenology_check_')) and name.endswith(('.met', '.apsimx', '.db', '.db-shm', '.db-wal', '.csv')):
                    os.remove(os.path.join(scen, name))
        
        logger.info(f"Simulation state reset to {start}")
    
    def load_simulation_state(self):
        """Load simulation state"""
        try:
            with self.get_db_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT [current_date] FROM simulation_state WHERE id = 1")
                result = cursor.fetchone()
            
            if result:
                loaded_date_str = result[0]
                
                try:
                    loaded_date = datetime.strptime(loaded_date_str, '%Y-%m-%d').date()
                    valid_start = self.sim_start
                    valid_end = self.sim_end
                    
                    if loaded_date < valid_start or loaded_date > valid_end:
                        logger.warning(f"Date {loaded_date} outside range, resetting")
                        self.current_sim_date = valid_start
                        self.save_simulation_state()
                    else:
                        self.current_sim_date = loaded_date
                        logger.info(f"Loaded simulation state: {self.current_sim_date}")
                        
                except ValueError as e:
                    logger.error(f"Invalid date format: {e}, resetting")
                    self.current_sim_date = self.sim_start
                    self.save_simulation_state()
            else:
                self.current_sim_date = self.sim_start
                self.save_simulation_state()
                logger.info("Starting from 2023-01-01")
                
        except Exception as e:
            logger.error(f"Error loading state: {e}")
            self.current_sim_date = self.sim_start
            self.save_simulation_state()
    
    def save_simulation_state(self):
        """Save current simulation state"""
        if not self.current_sim_date:
            return
            
        with self.get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE simulation_state 
                SET [current_date] = ?, last_updated = CURRENT_TIMESTAMP 
                WHERE id = 1
            """, (self.current_sim_date.strftime('%Y-%m-%d'),))
            conn.commit()
    
    def advance_simulation_day(self):
        """Advance simulation by one day"""
        if not self.current_sim_date:
            return False
            
        if self.current_sim_date >= self.sim_end:
            logger.info(f"Simulation completed - reached {self.sim_end}")
            logger.info("FULL RUN COMPLETE")
            return False
        
        self.current_sim_date += timedelta(days=1)
        self.save_simulation_state()
        
        logger.info(f"Advanced to: {self.current_sim_date.strftime('%Y-%m-%d')}")
        return True
    
    def check_weather_data_exists(self):
        """Check if weather data exists for current date"""
        try:
            weather_df = pd.read_csv(WEATHER_PATHS['actual'])
            weather_df['date'] = pd.to_datetime(weather_df['date'])
            current_date_str = self.current_sim_date.strftime('%Y-%m-%d')
            
            return current_date_str in weather_df['date'].dt.strftime('%Y-%m-%d').values
        except Exception as e:
            logger.error(f"Error checking weather data: {e}")
            return False
    
    def run_daily_simulation(self):
        """Run complete daily simulation"""
        logger.info(f"Running simulation for {self.current_sim_date.strftime('%Y-%m-%d')}")
    
        if not self.check_weather_data_exists():
            logger.warning(f"No weather data for {self.current_sim_date}")
            return self.advance_simulation_day()
    
        try:
            from trigger_engine import TriggerEngine
            from decision_engine import DecisionEngine
        
            # Run trigger detection
            trigger_engine = TriggerEngine(WEATHER_PATHS['actual'], WEATHER_PATHS['forecast'])
            new_triggers = trigger_engine.detect_initial_triggers(self.current_sim_date)
        
            # Run decision engine
            decision_engine = DecisionEngine(DB_PATHS['triggers_db'], WEATHER_PATHS['actual'], WEATHER_PATHS['forecast'])
        
            # Process decisions
            decision_engine.process_new_triggers(new_triggers, self.current_sim_date)
            decision_engine.check_verifications_due(self.current_sim_date)
            decision_engine.check_phenology_updates(self.current_sim_date)
            decision_engine.check_crop_failures(self.current_sim_date)
            decision_engine.check_active_simulations(self.current_sim_date)
        
            # Process SMS
            self.process_pending_sms()
        
        except Exception as e:
            logger.error(f"Error in daily simulation: {e}")
            import traceback
            traceback.print_exc()
    
        return self.advance_simulation_day()
    
    def process_pending_sms(self):
        """Process pending SMS messages"""
        try:
            from sms_manager import SMSManager
            sms_manager = SMSManager()
            sms_manager.process_pending_messages()
        except Exception as e:
            logger.error(f"Error processing SMS: {e}")
    
    def start_simulation(self):
        """Start the simulation"""
        logger.info("Starting Farmer Recommendation System - Iteration 4")
        self.load_simulation_state()
        
        if self.current_sim_date != self.sim_start:
            logger.error(f"Wrong start date: {self.current_sim_date}. Forcing reset...")
            self.force_reset_simulation_state()
            self.load_simulation_state()
        
        logger.info(f"Starting simulation from: {self.current_sim_date}")
        
        schedule.every(self.simulation_speed).seconds.do(self.simulation_tick)
        self.simulation_tick()
        
        while True:
            try:
                schedule.run_pending()
                time.sleep(5)
            except KeyboardInterrupt:
                logger.info("Simulation stopped by user")
                break
            except Exception as e:
                logger.error(f"Error in main loop: {e}")
                time.sleep(10)
    
    def run_to_completion(self):
        """Batch mode: run every simulated day back-to-back (no real-time delay)"""
        logger.info(f"Batch run {self.sim_start}..{self.sim_end}, strategy={SIMULATION_CONFIG['trigger_strategy']}")
        self.load_simulation_state()
        while self.run_daily_simulation():
            pass

    def simulation_tick(self):
        """Run one simulation day"""
        try:
            return self.run_daily_simulation()
        except Exception as e:
            logger.error(f"Error in simulation tick: {e}")
            import traceback
            traceback.print_exc()
            return True