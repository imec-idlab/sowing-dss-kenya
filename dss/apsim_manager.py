# apsim_manager.py

import os
import sqlite3
import pandas as pd
import subprocess
import logging
import time
import json
import shutil
from datetime import datetime, timedelta
from config import PATHS, APSIM_CONFIG, DB_PATHS, WEATHER_PATHS, PHENOLOGY_STAGES, SIMULATION_CONFIG

logger = logging.getLogger(__name__)

class ApsimManager:
    _first_weather_date = None

    def __init__(self):
        self.setup_directories()
        self.setup_apsim_database()
        self.maize_growth_days = 120
    
    def setup_directories(self):
        """Create necessary directories"""
        required_dirs = [
            PATHS['apsim_files_dir'],
            APSIM_CONFIG['scenarios_dir'],
            APSIM_CONFIG['generated_met_dir']
        ]
        for path in required_dirs:
            os.makedirs(path, exist_ok=True)
        logger.info("APSIM directories setup complete")
    
    def setup_apsim_database(self):
        """Setup database for storing APSIM outputs"""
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
        logger.info("APSIM outputs database setup complete")
    
    def calculate_tav_amp(self):
        """Calculate TAV and AMP from historical weather data"""
        try:
            weather_df = pd.read_csv(WEATHER_PATHS['actual'])
            weather_df['date'] = pd.to_datetime(weather_df['date'])
            
            if len(weather_df) < 365:
                return 22.0, 3.0  # Default values
            
            # Use available temperature columns
            temp_column = None
            for col in ['tmax', 'forecast_tmax', 'actual_tmax', 'forecast_tavg', 'actual_tavg']:
                if col in weather_df.columns:
                    temp_column = col
                    break
            
            if not temp_column:
                return 22.0, 3.0
            
            # Calculate monthly averages
            weather_df['month'] = weather_df['date'].dt.month
            monthly_avg = weather_df.groupby('month')[temp_column].mean()
            
            # TAV: Annual average temperature
            tav = monthly_avg.mean()
            
            # AMP: Annual amplitude (difference between hottest and coldest month)
            amp = (monthly_avg.max() - monthly_avg.min()) / 2
            
            return round(tav, 2), round(amp, 2)
        except Exception as e:
            logger.error(f"Error calculating TAV/AMP: {e}")
            return 22.0, 3.0
    
    def generate_met_file(self, alert_id, sowing_date, end_date):
        """Generate complete MET file from CSV weather data"""
        try:
            met_filename = f"alert_{alert_id}_{sowing_date.replace('-', '')}.met"
            met_filepath = os.path.join(APSIM_CONFIG['scenarios_dir'], met_filename)
            
            logger.info(f"Generating MET file for alert {alert_id}, sowing {sowing_date} to {end_date}")
            
            # Read weather data
            actual_df = pd.read_csv(WEATHER_PATHS['actual'])
            forecast_df = pd.read_csv(WEATHER_PATHS['forecast'])
            
            # Convert dates
            actual_df['date'] = pd.to_datetime(actual_df['date'])
            forecast_df['date'] = pd.to_datetime(forecast_df['date'])
            
            # Crops grow on OBSERVED weather only (forecasts drive decisions, not outcomes)
            combined_df = actual_df.sort_values('date')
            
            # Filter for the required date range
            sowing_dt = pd.to_datetime(sowing_date)
            end_dt = pd.to_datetime(end_date)
            
            weather_data = combined_df[
                (combined_df['date'] >= sowing_dt) & 
                (combined_df['date'] <= end_dt)
            ].copy()
            
            logger.info(f"Found {len(weather_data)} days of weather data for MET file")
            
            required_days = (end_dt - sowing_dt).days + 1
            if len(weather_data) < required_days:
                logger.warning(f"Only {len(weather_data)} of {required_days} days of weather available for MET file")
            
            # Calculate TAV and AMP
            tav, amp = self.calculate_tav_amp()
            logger.info(f"Calculated TAV: {tav}, AMP: {amp}")
            
            # Generate MET content
            met_content = self.create_met_content(weather_data, alert_id, sowing_date, tav, amp)
            
            # Write MET file to scenarios directory
            with open(met_filepath, 'w') as f:
                f.write(met_content)
            
            logger.info(f"Generated MET file: {met_filepath} with {len(weather_data)} days of data")
            return met_filepath
            
        except Exception as e:
            logger.error(f"Error generating MET file: {e}")
            import traceback
            traceback.print_exc()
            return None
    
    def extend_weather_data(self, weather_data, start_date, end_date):
        """Extend weather data with averages if needed"""
        try:
            extended_data = []
            current_date = start_date
            
            while current_date <= end_date:
                # Check if we have data for this date
                existing = weather_data[weather_data['date'] == current_date]
                if not existing.empty:
                    extended_data.append(existing.iloc[0])
                else:
                    # Use average values with proper column mapping
                    avg_row = {
                        'date': current_date,
                        'radn': 20.0, 'forecast_radn': 20.0, 'actual_radn': 20.0,
                        'tmax': 30.0, 'forecast_tmax': 30.0, 'actual_tmax': 30.0,
                        'tmin': 20.0, 'forecast_tmin': 20.0, 'actual_tmin': 20.0,
                        'rain': 5.0, 'forecast_rain': 5.0, 'actual_rain': 5.0,
                        'rh': 70.0, 'forecast_rh': 70.0, 'actual_rh': 70.0,
                        'wind': 2.0, 'forecast_wind': 2.0, 'actual_wind': 2.0
                    }
                    extended_data.append(avg_row)
                
                current_date += timedelta(days=1)
            
            return pd.DataFrame(extended_data)
        except Exception as e:
            logger.error(f"Error extending weather data: {e}")
            return weather_data
    
    def create_met_content(self, weather_data, alert_id, sowing_date, tav, amp):
        """Create MET file content from weather data"""
        met_header = f"""[weather.met.weather]
station_name = Alert_{alert_id}
latitude = {SIMULATION_CONFIG['site_latitude']}
longitude = {SIMULATION_CONFIG['site_longitude']}
tav = {tav}
amp = {amp}

! Generated from CSV weather data for sowing date: {sowing_date}
! Date format: year day radn maxt mint rain vp wind

year  day  radn  maxt   mint  rain    vp   wind
()   () (MJ/m^2) (oC)  (oC)  (mm) (hPa) (m/s)
"""
        
        met_lines = []
        for _, row in weather_data.iterrows():
            date = row['date']
            if isinstance(date, str):
                date = pd.to_datetime(date)
            
            year = date.year
            day_of_year = date.timetuple().tm_yday
            
            # Get weather values with proper column fallbacks
            radn = row.get('radn', row.get('forecast_radn', row.get('actual_radn', 20.0)))
            maxt = row.get('tmax', row.get('forecast_tmax', row.get('actual_tmax', 30.0)))
            mint = row.get('tmin', row.get('forecast_tmin', row.get('actual_tmin', 20.0)))
            rain = row.get('rain', row.get('forecast_rain', row.get('actual_rain', 5.0)))
            rh = row.get('rh', row.get('forecast_rh', row.get('actual_rh', 70.0)))
            
            # Calculate vapor pressure
            tavg = (maxt + mint) / 2
            es = 6.112 * 2.71828**((17.67 * tavg) / (tavg + 243.5))
            vp = (rh / 100) * es
            
            wind = row.get('wind', row.get('forecast_wind', row.get('actual_wind', 2.0)))
            
            met_line = f"{year} {day_of_year:3d} {radn:6.1f} {maxt:5.1f} {mint:5.1f} {rain:5.1f} {vp:5.1f} {wind:5.1f}"
            met_lines.append(met_line)
        
        return met_header + '\n'.join(met_lines)
    
    def create_sowing_manager_code(self, sowing_date):
        """Create sowing manager code that sows on the specified date"""
        sowing_dt = datetime.strptime(sowing_date, '%Y-%m-%d')
        sowing_date_str = sowing_dt.strftime('%Y-%m-%d')
        
        sowing_code = f'''
using System;
using Models.Core;
using Models.PMF;

namespace Models
{{
    [Serializable]
    public class Script : Model
    {{
        [Link] private Plant Maize;
        [Link] private Clock Clock;
        
        private bool hasSown = false;

        [EventSubscribe("DoManagement")]
        private void OnDoManagement(object sender, EventArgs e)
        {{
            // Sow on the specified sowing date (format: 01-Jan)
            if (!hasSown && Clock.Today.ToString("yyyy-MM-dd") == "{sowing_date_str}")
            {{
                try
                {{
                    Maize.Sow(
                        population: 4.0,
                        cultivar: "Makueni", 
                        depth: 50.0,
                        rowSpacing: 750.0
                    );
                    hasSown = true;
                    System.Console.WriteLine("SOWING COMPLETED: " + Clock.Today + " - Maize sown successfully");
                }}
                catch (Exception ex)
                {{
                    System.Console.WriteLine("SOWING FAILED: " + ex.Message);
                }}
            }}
        }}
    }}
}}
'''
        return sowing_code
    
    def repair_json_file(self, file_path):
        """Repair APSIM JSON file that has extra data or formatting issues"""
        try:
            logger.info(f"Attempting to repair JSON file: {file_path}")
            
            with open(file_path, 'r') as f:
                content = f.read()
            
            # Try to find the end of valid JSON
            # Look for the main closing brackets
            brace_count = 0
            bracket_count = 0
            valid_end = 0
            
            for i, char in enumerate(content):
                if char == '{':
                    brace_count += 1
                elif char == '}':
                    brace_count -= 1
                elif char == '[':
                    bracket_count += 1
                elif char == ']':
                    bracket_count -= 1
                
                # If we've closed all braces and brackets, this might be the end
                if brace_count == 0 and bracket_count == 0 and i > 1000:  # Ensure we're not at the very beginning
                    valid_end = i + 1
                    break
            
            if valid_end > 0:
                repaired_content = content[:valid_end]
                # Validate it's proper JSON
                json.loads(repaired_content)
                logger.info(f"Successfully repaired JSON file, truncated at position {valid_end}")
                return repaired_content
            else:
                logger.error("Could not find valid JSON end in file")
                return None
                
        except Exception as e:
            logger.error(f"Error repairing JSON file: {e}")
            return None
    
    def load_apsim_template(self):
        """Load APSIM template with error handling for malformed JSON"""
        template_path = APSIM_CONFIG['base_template']
        
        if not os.path.exists(template_path):
            logger.error(f"APSIM template not found: {template_path}")
            return None
        
        try:
            # First try normal JSON load
            with open(template_path, 'r') as f:
                apsim_data = json.load(f)
            logger.info("Successfully loaded APSIM template with standard JSON")
            return apsim_data
            
        except json.JSONDecodeError as e:
            logger.warning(f"Standard JSON load failed: {e}. Attempting repair...")
            
            # Try to repair the file
            repaired_content = self.repair_json_file(template_path)
            if repaired_content:
                try:
                    apsim_data = json.loads(repaired_content)
                    logger.info("Successfully loaded repaired APSIM template")
                    return apsim_data
                except json.JSONDecodeError as e2:
                    logger.error(f"Repaired JSON also failed: {e2}")
            
            # Last resort: create a minimal valid APSIM template
            logger.info("Creating minimal APSIM template as fallback")
            return self.create_minimal_apsim_template()
            
        except Exception as e:
            logger.error(f"Unexpected error loading template: {e}")
            return self.create_minimal_apsim_template()
    
    def create_minimal_apsim_template(self):
        """Create a minimal valid APSIM template when the main one fails"""
        minimal_template = {
            "$type": "Models.Core.Simulations, Models",
            "Version": 195,
            "Name": "Simulations",
            "Children": [
                {
                    "$type": "Models.Core.Simulation, Models",
                    "Name": "Simulation",
                    "Children": [
                        {
                            "$type": "Models.Clock, Models",
                            "Start": "2023-01-01T00:00:00",
                            "End": "2023-12-31T00:00:00",
                            "Name": "Clock"
                        },
                        {
                            "$type": "Models.Summary, Models",
                            "Name": "Summary"
                        },
                        {
                            "$type": "Models.Climate.Weather, Models",
                            "FileName": "weather.met",
                            "Name": "Weather"
                        },
                        {
                            "$type": "Models.Zones.Zone, Models",
                            "Name": "Field",
                            "Area": 1.0,
                            "Children": [
                                {
                                    "$type": "Models.Soils.Soil, Models",
                                    "Name": "Soil",
                                    "Children": [
                                        {
                                            "$type": "Models.Soils.SoilCrop, Models",
                                            "Name": "Maize"
                                        }
                                    ]
                                },
                                {
                                    "$type": "Models.PMF.Plant, Models",
                                    "Name": "Maize"
                                }
                            ]
                        },
                        {
                            "$type": "Models.Manager, Models",
                            "Name": "SowManager",
                            "CodeArray": [
                                "using System;",
                                "using Models.Core;",
                                "using Models.PMF;",
                                "",
                                "namespace Models",
                                "{",
                                "    [Serializable]",
                                "    public class Script : Model",
                                "    {",
                                "        [Link] private Plant Maize;",
                                "        [Link] private Clock Clock;",
                                "        ",
                                "        private bool hasSown = false;",
                                "",
                                "        [EventSubscribe(\"DoManagement\")]",
                                "        private void OnDoManagement(object sender, EventArgs e)",
                                "        {",
                                "            if (!hasSown && Clock.Today.DayOfYear == 100)",
                                "            {",
                                "                Maize.Sow(population: 4.0, cultivar: \"Makueni\", depth: 50.0, rowSpacing: 750.0);",
                                "                hasSown = true;",
                                "            }",
                                "        }",
                                "    }",
                                "}"
                            ]
                        },
                        {
                            "$type": "Models.Report, Models",
                            "Name": "Report",
                            "VariableNames": [
                                "Clock.Today", 
                                "Maize.Phenology.Stage", 
                                "Maize.AboveGround.Wt", 
                                "Maize.Grain.Wt", 
                                "Maize.Leaf.LAI",
                                "Maize.Phenology.CurrentStageName",
                                "Maize.Phenology.StageCode"
                            ],
                            "EventNames": ["DoReport"]
                        }
                    ]
                }
            ]
        }
        logger.info("Created minimal APSIM template as fallback")
        return minimal_template
    
    def update_report_events(self, simulation):
        """CRITICAL FIX: Ensure Report uses DoReport event instead of Harvesting"""
        if 'Children' not in simulation:
            return
        
        for child in simulation['Children']:
            if child.get('$type') == 'Models.Report, Models':
                # FIX: Replace any Harvesting event with DoReport
                if 'EventNames' in child:
                    # Remove any Harvesting events and replace with DoReport
                    events = child['EventNames']
                    if isinstance(events, list):
                        # Replace any harvesting-related events with DoReport
                        new_events = []
                        for event in events:
                            if 'harvest' in event.lower() or 'Harvesting' in event:
                                logger.info(f"Replacing event: {event} with DoReport")
                                new_events.append("DoReport")
                            else:
                                new_events.append(event)
                        
                        # If no DoReport found, add it
                        if "DoReport" not in new_events:
                            new_events.append("DoReport")
                        
                        child['EventNames'] = new_events
                    else:
                        # If EventNames is not a list, set it to DoReport
                        child['EventNames'] = ["DoReport"]
                
                logger.info(f"Updated Report events to: {child.get('EventNames', [])}")
    
    def create_apsim_file(self, alert_id, sowing_date, current_date, met_filename):
        """Create APSIM file with automatic sowing on the verified date"""
        try:
            # Load APSIM template with error handling
            apsim_data = self.load_apsim_template()
            if not apsim_data:
                logger.error("Failed to load APSIM template")
                return None, None
            
            # Convert dates to proper format
            sowing_dt = datetime.strptime(sowing_date, '%Y-%m-%d')
            current_dt = datetime.strptime(current_date, '%Y-%m-%d')
            
            # Start before sowing (spin-up) so pre-sowing rain is in the soil water balance
            start_date_str = self.simulation_start(sowing_dt).strftime('%Y-%m-%dT00:00:00')
            end_date_str = current_dt.strftime('%Y-%m-%dT00:00:00')
            
            logger.info(f"Creating APSIM simulation: Start={start_date_str}, End={end_date_str}")
            
            # Update simulation components - navigate to the actual simulation
            simulations = apsim_data['Children']
            simulation = None
            
            # Find the main simulation (not DataStore)
            for sim in simulations:
                if sim.get('$type') == 'Models.Core.Simulation, Models':
                    simulation = sim
                    break
            
            if not simulation:
                # If no simulation found, use the first child
                simulation = simulations[0] if simulations else None
            
            if not simulation:
                logger.error("Could not find main simulation in template")
                return None, None
            
            # Update clock with correct dates
            clock_updated = False
            for child in simulation.get('Children', []):
                if child.get('$type') == 'Models.Clock, Models':
                    child['Start'] = start_date_str  # spin-up start
                    child['End'] = end_date_str      # Current simulation date
                    clock_updated = True
                    logger.info(f"Updated Clock: Start={child['Start']}, End={child['End']}")
                
                if child.get('$type') == 'Models.Climate.Weather, Models':
                    child['FileName'] = met_filename  # Use generated MET file
                    logger.info(f"Updated Weather file: {met_filename}")
            
            # CRITICAL FIX: Update Report events to use DoReport
            self.update_report_events(simulation)
            
            # If no clock was found, add one
            if not clock_updated:
                clock_component = {
                    "$type": "Models.Clock, Models",
                    "Start": start_date_str,
                    "End": end_date_str,
                    "Name": "Clock"
                }
                simulation['Children'].append(clock_component)
                logger.info("Added Clock component")
            
            # Remove existing SowManager and replace with our custom one
            simulation_children = simulation.get('Children', [])
            updated_children = []
            
            for child in simulation_children:
                if child.get('$type') == 'Models.Manager, Models' and child.get('Name') == 'SowManager':
                    # Skip the old SowManager - we'll add our custom one
                    logger.info("Removed old SowManager")
                    continue
                updated_children.append(child)
            
            # Add our custom sowing manager that sows on the verified date
            custom_sowing_manager = {
                "$type": "Models.Manager, Models",
                "Name": "CustomSowManager",
                "CodeArray": self.create_sowing_manager_code(sowing_date).strip().split('\n'),
                "Children": []
            }
            
            updated_children.append(custom_sowing_manager)
            simulation['Children'] = updated_children
            
            # Update simulation name to be unique
            simulation['Name'] = f"Alert_{alert_id}_{current_date.replace('-', '')}"
            
            # Save APSIM file
            sim_name = f"phenology_check_{alert_id}_{current_date.replace('-', '')}"
            apsim_path = os.path.join(APSIM_CONFIG['scenarios_dir'], f"{sim_name}.apsimx")
            
            with open(apsim_path, 'w') as f:
                json.dump(apsim_data, f, indent=2)
            
            logger.info(f"Created APSIM file: {apsim_path}")
            logger.info(f"Simulation period: {start_date_str} to {end_date_str}")
            logger.info(f"Automatic sowing configured for: {sowing_date}")
            
            return apsim_path, sim_name
            
        except Exception as e:
            logger.error(f"Error creating APSIM file: {e}")
            import traceback
            traceback.print_exc()
            return None, None
    
    def run_phenology_check(self, alert_id, sowing_date, current_date):
        """Run APSIM simulation for phenology check"""
        try:
            logger.info(f"Starting phenology check for alert {alert_id}, sowing: {sowing_date}, current: {current_date}")
            
            # The simulation starts SPIN-UP days before sowing so that the soil water at
            # sowing reflects the observed rain before it (true vs false onset).
            sowing_dt = datetime.strptime(sowing_date, '%Y-%m-%d')
            start_dt = self.simulation_start(sowing_dt)
            end_dt = datetime.strptime(current_date, '%Y-%m-%d')
            met_start = start_dt.strftime('%Y-%m-%d')
            end_date_str = end_dt.strftime('%Y-%m-%d')

            logger.info(f"MET file date range: {met_start} to {end_date_str} (sowing {sowing_date})")

            met_filepath = self.generate_met_file(alert_id, met_start, end_date_str)
            if not met_filepath:
                logger.error(f"Failed to generate MET file for alert {alert_id}")
                return None
            
            met_filename = os.path.basename(met_filepath)
            logger.info(f"Using MET file: {met_filename}")
            
            # Create APSIM file with CORRECT dates and automatic sowing
            apsim_file, sim_name = self.create_apsim_file(alert_id, sowing_date, current_date, met_filename)
            if not apsim_file:
                logger.error(f"Failed to create APSIM file for alert {alert_id}")
                return None
            
            logger.info(f"Successfully created APSIM file: {apsim_file}")
            
            # Store simulation record
            conn = sqlite3.connect(DB_PATHS['apsim_outputs_db'])
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO apsim_simulations 
                (alert_id, simulation_name, sowing_date, simulation_date, status, met_file)
                VALUES (?, ?, ?, ?, 'phenology_check', ?)
            """, (alert_id, sim_name, sowing_date, current_date, met_filename))
            simulation_id = cursor.lastrowid
            conn.commit()
            conn.close()
            
            # Run APSIM simulation
            logger.info(f"Starting APSIM simulation for alert {alert_id}")
            success, output_data = self.run_apsim_simulation(apsim_file, sim_name)
            
            if success and output_data:
                logger.info(f"APSIM simulation completed successfully for alert {alert_id}")
                self.store_phenology_data(simulation_id, current_date, output_data)
                
                # Check crop status
                crop_status = self.check_crop_status(alert_id, sowing_date, current_date, output_data)
                
                if crop_status == 'failed':
                    logger.info(f"Crop failure detected for alert {alert_id}")
                    self.record_crop_failure(alert_id, current_date, output_data['stage'],
                                           output_data['grain_weight'],
                                           output_data.get('failure_reason', 'Crop failure detected'))
                    return {'status': 'failed', 'phenology_data': output_data}
                elif crop_status == 'harvested':
                    logger.info(f"Crop harvested for alert {alert_id}")
                    self.record_crop_harvest(alert_id, current_date, output_data['grain_weight'], output_data['biomass'])
                    return {'status': 'harvested', 'phenology_data': output_data}
                else:
                    logger.info(f"Phenology check completed for alert {alert_id}")
                    return {'status': 'growing', 'phenology_data': output_data}
            else:
                logger.error(f"Phenology check failed for alert {alert_id}")
                return None
            
        except Exception as e:
            logger.error(f"Error in phenology check: {e}")
            import traceback
            traceback.print_exc()
            return None
    
    def run_apsim_simulation(self, apsim_file, sim_name):
        """Execute APSIM simulation"""
        try:
            abs_scenarios = os.path.abspath(APSIM_CONFIG['scenarios_dir'])
            
            # FIXED: Use correct scenarios directory path - mount as /scenarios
            cmd = [
                "docker", "run", "--rm", 
                "--memory=1g", "--cpus=1.0",
                "-v", f"{abs_scenarios}:/scenarios",
                "apsimx-cli", 
                "run", f"/scenarios/{os.path.basename(apsim_file)}"
            ]
            
            logger.info(f"Running APSIM: {' '.join(cmd)}")
            
            result = subprocess.run(
                cmd, 
                capture_output=True, 
                text=True, 
                timeout=300,
                cwd=abs_scenarios
            )
            
            # Check for output files
            output_db = os.path.join(abs_scenarios, f"{sim_name}.db")
            time.sleep(2)
            
            if os.path.exists(output_db) and os.path.getsize(output_db) > 1024:
                logger.info(f"APSIM output created: {output_db}")
                output_data = self.extract_output_data(output_db)
                return True, output_data
            else:
                logger.error("No APSIM output created")
                logger.error(f"STDOUT: {result.stdout[-500:]}")
                logger.error(f"STDERR: {result.stderr[-500:]}")
                return False, None
                
        except subprocess.TimeoutExpired:
            logger.error("APSIM simulation timed out")
            return False, None
        except Exception as e:
            logger.error(f"Error running APSIM: {e}")
            return False, None
    
    def extract_output_data(self, db_file):
        """Extract phenology data from APSIM output"""
        try:
            conn = sqlite3.connect(db_file)
            cursor = conn.cursor()
            
            # Get table names
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
            tables = [table[0] for table in cursor.fetchall()]
            
            target_table = None
            for table in tables:
                if 'Report' in table:
                    target_table = table
                    break
            if not target_table and tables:
                target_table = tables[0]
            
            if not target_table:
                logger.error("No tables found in APSIM output")
                return None
            
            # Get all data to find the most recent valid data
            query = f"SELECT * FROM {target_table} ORDER BY rowid"
            df = pd.read_sql_query(query, conn)
            conn.close()
            
            if df.empty:
                logger.error("No data in APSIM output")
                return None
            
            # Find the last row that has actual crop data
            crop_data_row = None
            for i in range(len(df)-1, -1, -1):
                row = df.iloc[i]
                # Check if we have meaningful crop data
                grain_wt = row.get('Maize.Grain.Wt', 0) if 'Maize.Grain.Wt' in row else 0
                biomass = row.get('Maize.AboveGround.Wt', 0) if 'Maize.AboveGround.Wt' in row else 0
                stage = row.get('Maize.Phenology.Stage', 0) if 'Maize.Phenology.Stage' in row else 0
                
                if grain_wt > 0 or biomass > 0.1 or stage > 1:  # Some reasonable threshold
                    crop_data_row = row
                    break
            
            # If no crop data found, use the latest row
            if crop_data_row is None:
                crop_data_row = df.iloc[-1]
                logger.warning("No meaningful crop data found, using latest state")
            
            columns = df.columns.tolist()
            
            # Parse data
            phenology_data = self.parse_apsim_output(crop_data_row, columns)
            logger.info(f"Extracted phenology data: {phenology_data}")
            return phenology_data
            
        except Exception as e:
            logger.error(f"Error extracting output data: {e}")
            return None
    
    def parse_apsim_output(self, row, columns):
        """Parse APSIM output row to extract phenology data"""
        stage = "Sowing"
        stage_code = 0
        grain_weight = 0
        biomass = 0
        lai = 0
        
        for col in columns:
            value = row[col]
            if pd.isna(value):
                continue
                
            col_lower = col.lower()
            
            if col_lower == 'maize.phenology.stage':
                try:
                    stage_code = int(float(value))
                    stage = PHENOLOGY_STAGES.get(stage_code, 'Unknown')
                except (ValueError, TypeError):
                    pass
            
            if col_lower == 'maize.grain.wt':  # g/m2
                try:
                    grain_weight = float(value)
                except (ValueError, TypeError):
                    pass
            
            if any(keyword in col_lower for keyword in ['aboveground.wt', 'biomass', 'weight', 'mass']):
                try:
                    # Look for above ground biomass
                    if col_lower == 'maize.aboveground.wt':
                        biomass = float(value)
                except (ValueError, TypeError):
                    pass
            
            if 'lai' in col_lower:
                try:
                    lai = float(value)
                except (ValueError, TypeError):
                    pass
        
        return {
            'stage': stage,
            'stage_code': stage_code,
            'grain_weight': grain_weight,
            'biomass': biomass,
            'lai': lai,
            'soil_water': 150
        }
    
    def store_phenology_data(self, simulation_id, check_date, phenology_data):
        """Store phenology data in database"""
        try:
            conn = sqlite3.connect(DB_PATHS['apsim_outputs_db'])
            cursor = conn.cursor()
            
            cursor.execute("""
                INSERT INTO phenology_data 
                (simulation_id, check_date, phenology_stage, stage_code, grain_wt, biomass, lai, soil_water)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                simulation_id,
                check_date,
                phenology_data['stage'],
                phenology_data['stage_code'],
                phenology_data['grain_weight'],
                phenology_data['biomass'],
                phenology_data['lai'],
                phenology_data['soil_water']
            ))
            
            conn.commit()
            conn.close()
            logger.info(f"Stored phenology data: {phenology_data['stage']}")
            
        except Exception as e:
            logger.error(f"Error storing phenology data: {e}")
    
    def simulation_start(self, sowing_dt):
        """Spin-up start date: SPINUP_DAYS before sowing, not before the first weather record."""
        start = sowing_dt - timedelta(days=SIMULATION_CONFIG['apsim_spinup_days'])
        if ApsimManager._first_weather_date is None:
            df = pd.read_csv(WEATHER_PATHS['actual'], usecols=['date'])
            ApsimManager._first_weather_date = pd.to_datetime(df['date']).min().to_pydatetime()
        return max(start, ApsimManager._first_weather_date)

    def check_crop_status(self, alert_id, sowing_date, current_date, phenology_data):
        """Check if crop has failed or been harvested"""
        try:
            sowing_dt = datetime.strptime(sowing_date, '%Y-%m-%d')
            current_dt = datetime.strptime(current_date, '%Y-%m-%d')
            days_after_sowing = (current_dt - sowing_dt).days
            
            logger.info(f"Crop status: Day {days_after_sowing}, Stage: {phenology_data['stage']}, Grain: {phenology_data['grain_weight']} kg/ha")
            
            code = phenology_data.get('stage_code', 0)
            # Failure: seed did not emerge (APSIM stage < 3) within the allowed days,
            # i.e. sown into soil too dry to germinate - a false onset
            if code < 3 and days_after_sowing >= SIMULATION_CONFIG['emergence_deadline_days']:
                phenology_data['failure_reason'] = f"No emergence within {days_after_sowing} days of sowing"
                return 'failed'

            # Harvest at physiological maturity (stage 10 Maturity / 11 HarvestRipe)
            if code >= 10:
                return 'harvested'
                        
            # Safety net: crop still not mature long after sowing
            if days_after_sowing >= SIMULATION_CONFIG['max_crop_days']:
                return 'harvested'
            
            return 'growing'
                
        except Exception as e:
            logger.error(f"Error checking crop status: {e}")
            return 'growing'
    
    def record_crop_failure(self, alert_id, failure_date, failure_stage, grain_weight, failure_reason):
        """Record crop failure"""
        try:
            conn = sqlite3.connect(DB_PATHS['apsim_outputs_db'])
            cursor = conn.cursor()
            
            cursor.execute("""
                INSERT INTO crop_failures 
                (alert_id, failure_date, failure_stage, final_grain_weight, failure_reason)
                VALUES (?, ?, ?, ?, ?)
            """, (alert_id, failure_date, failure_stage, grain_weight, failure_reason))
            
            conn.commit()
            conn.close()
            logger.info(f"Recorded crop failure: {failure_reason}")
            
        except Exception as e:
            logger.error(f"Error recording crop failure: {e}")
    
    def record_crop_harvest(self, alert_id, harvest_date, grain_weight, biomass):
        """Record crop harvest"""
        try:
            conn = sqlite3.connect(DB_PATHS['apsim_outputs_db'])
            cursor = conn.cursor()
            
            cursor.execute("""
                INSERT INTO crop_harvests 
                (alert_id, harvest_date, final_grain_weight, final_biomass)
                VALUES (?, ?, ?, ?)
            """, (alert_id, harvest_date, grain_weight, biomass))
            
            conn.commit()
            conn.close()
            logger.info(f"Recorded crop harvest: {grain_weight} kg/ha")
            
        except Exception as e:
            logger.error(f"Error recording crop harvest: {e}")