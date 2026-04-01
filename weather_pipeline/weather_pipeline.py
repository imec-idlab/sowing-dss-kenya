#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
COMPLETE WEATHER PIPELINE - ALL DATA SOURCES INTEGRATED
Open-Meteo + ERA5 + Sensor Data
"""
import pandas as pd
import numpy as np
import logging
import os
import sys
import sqlite3
import requests
from datetime import datetime, timedelta
from pathlib import Path
import warnings
warnings.filterwarnings('ignore')

# Install required packages if not available
try:
    import openmeteo_requests
    import requests_cache
    from retry_requests import retry
except ImportError:
    print("Installing required packages...")
    os.system("pip install openmeteo-requests requests-cache retry-requests")
    import openmeteo_requests
    import requests_cache
    from retry_requests import retry

# =============================================================================
# CONFIGURATION
# =============================================================================

BASE_DIR = Path("/home/konyango/weather_pipeline")

# Directory paths
DATA_DIR = BASE_DIR / "data"
SENSOR_DATA_DIR = DATA_DIR / "sensor_data"
OPENMETEO_DATA_DIR = DATA_DIR / "openmeteo_data"
ERA5_PROCESSED_DIR = DATA_DIR / "era5_processed"
OUTPUT_DIR = BASE_DIR / "output"
LOGS_DIR = BASE_DIR / "logs"
BACKUPS_DIR = BASE_DIR / "backups"

# Create all directories
for directory in [DATA_DIR, SENSOR_DATA_DIR, OPENMETEO_DATA_DIR, ERA5_PROCESSED_DIR, OUTPUT_DIR, LOGS_DIR, BACKUPS_DIR]:
    directory.mkdir(parents=True, exist_ok=True)

# Sensor database path
SENSOR_DB_PATH = "/var/lib/libelium/sensor_readings.db"

# Exact Siaya location
LATITUDE = 0.018807
LONGITUDE = 34.323818

# =============================================================================
# LOGGING SETUP
# =============================================================================

def setup_logging():
    """Setup logging with proper file handling"""
    try:
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        log_file = LOGS_DIR / f"pipeline_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s - %(levelname)s - %(message)s',
            handlers=[
                logging.FileHandler(str(log_file)),
                logging.StreamHandler(sys.stdout)
            ]
        )
        
        logger = logging.getLogger(__name__)
        logger.info("=== COMPLETE WEATHER PIPELINE STARTED ===")
        logger.info(f"Log file: {log_file}")
        
        return logger, log_file
        
    except Exception as e:
        print(f"Logging setup failed: {e}")
        logging.basicConfig(level=logging.INFO)
        return logging.getLogger(__name__), Path("fallback.log")

# =============================================================================
# DATA SAVING FUNCTIONS
# =============================================================================

def save_sensor_data(sensor_data: pd.DataFrame, logger):
    """Save sensor data to data directory"""
    try:
        if sensor_data.empty:
            logger.warning("No sensor data to save")
            return
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"sensor_data_{timestamp}.csv"
        filepath = SENSOR_DATA_DIR / filename
        
        sensor_data.to_csv(filepath, index=False)
        logger.info(f"Saved sensor data to: {filepath}")
        
        latest_file = SENSOR_DATA_DIR / "sensor_data_latest.csv"
        sensor_data.to_csv(latest_file, index=False)
        
    except Exception as e:
        logger.error(f"Failed to save sensor data: {e}")

def save_openmeteo_data(openmeteo_data: pd.DataFrame, logger):
    """Save Open-Meteo data to data directory"""
    try:
        if openmeteo_data.empty:
            logger.warning("No Open-Meteo data to save")
            return
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"openmeteo_data_{timestamp}.csv"
        filepath = OPENMETEO_DATA_DIR / filename
        
        openmeteo_data.to_csv(filepath, index=False)
        logger.info(f"Saved Open-Meteo data to: {filepath}")
        
        latest_file = OPENMETEO_DATA_DIR / "openmeteo_data_latest.csv"
        openmeteo_data.to_csv(latest_file, index=False)
        
    except Exception as e:
        logger.error(f"Failed to save Open-Meteo data: {e}")

def save_final_integrated_data(final_data: pd.DataFrame, logger):
    """Save the final integrated dataset with proper column order"""
    try:
        if final_data.empty:
            logger.warning("No final data to save")
            return
        
        # Ensure proper column order for CSV output
        required_columns = ['date', 'radn', 'maxt', 'mint', 'rain', 'wind', 'vp', 'rh', 'tav', 'source']
        
        # Add missing columns with default values
        for col in required_columns:
            if col not in final_data.columns:
                if col == 'radn':
                    final_data['radn'] = 15.0
                elif col == 'maxt':
                    final_data['maxt'] = 28.0
                elif col == 'mint':
                    final_data['mint'] = 16.0
                elif col == 'rain':
                    final_data['rain'] = 0.0
                elif col == 'wind':
                    final_data['wind'] = 2.0
                elif col == 'vp':
                    final_data['vp'] = 17.0
                elif col == 'rh':
                    final_data['rh'] = 70.0
                elif col == 'tav':
                    final_data['tav'] = (final_data['maxt'] + final_data['mint']) / 2
                elif col == 'source':
                    final_data['source'] = 'integrated'
        
        # Reorder columns
        final_data = final_data[required_columns]
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"final_integrated_data_{timestamp}.csv"
        filepath = DATA_DIR / filename
        
        final_data.to_csv(filepath, index=False)
        logger.info(f"Saved final integrated data to: {filepath}")
        
        latest_file = DATA_DIR / "final_integrated_data_latest.csv"
        final_data.to_csv(latest_file, index=False)
        
    except Exception as e:
        logger.error(f"Failed to save final data: {e}")

# =============================================================================
# SENSOR DATA FUNCTIONS (FIXED VERSION)
# =============================================================================

def load_sensor_data_comprehensive(logger) -> pd.DataFrame:
    """Load and process sensor data from database with complete APSIM variables"""
    try:
        logger.info("Loading sensor data from database...")
        
        if not os.path.exists(SENSOR_DB_PATH):
            logger.error(f"Sensor database not found at: {SENSOR_DB_PATH}")
            return pd.DataFrame()
        
        # Get data from last 45 days
        end_date = datetime.now()
        start_date = end_date - timedelta(days=45)
        
        logger.info(f"Fetching sensor data from {start_date.date()} to {end_date.date()}")
        
        conn = sqlite3.connect(SENSOR_DB_PATH)
        query = """
        SELECT 
            datetime(timestamp, 'unixepoch') as datetime,
            variable_name,
            value_measure,
            value_units,
            device_serial
        FROM sensor_readings 
        WHERE timestamp BETWEEN ? AND ?
        ORDER BY datetime
        """
        
        sensor_raw = pd.read_sql_query(query, conn, params=(
            int(start_date.timestamp()), 
            int(end_date.timestamp())
        ))
        conn.close()
        
        if sensor_raw.empty:
            logger.warning("No sensor data found in database for the specified period")
            return pd.DataFrame()
        
        logger.info(f"Raw sensor data: {len(sensor_raw)} records")
        
        # Process the data
        sensor_raw['datetime'] = pd.to_datetime(sensor_raw['datetime'])
        sensor_raw['date'] = sensor_raw['datetime'].dt.date
        
        # Check for specific variables we need
        available_variables = sensor_raw['variable_name'].unique()
        logger.info(f"Available sensor variables: {list(available_variables)}")
        
        # Focus on key variables: temperature and humidity
        key_variables = ['temperature', 'humidity']
        available_key_vars = [var for var in key_variables if var in available_variables]
        
        if not available_key_vars:
            logger.warning("No temperature or humidity data found in sensor readings")
            return pd.DataFrame()
        
        logger.info(f"Processing key variables: {available_key_vars}")
        
        # Filter for key variables only
        sensor_filtered = sensor_raw[sensor_raw['variable_name'].isin(available_key_vars)].copy()
        
        if sensor_filtered.empty:
            logger.warning("No data after filtering for key variables")
            return pd.DataFrame()
        
        # Convert value_measure to numeric
        sensor_filtered['value_measure'] = pd.to_numeric(sensor_filtered['value_measure'], errors='coerce')
        
        # Create daily aggregates
        daily_sensor = sensor_filtered.pivot_table(
            index='date', 
            columns='variable_name', 
            values='value_measure',
            aggfunc='median'
        ).reset_index()
        
        daily_sensor['date'] = pd.to_datetime(daily_sensor['date'])
        daily_sensor['source'] = 'sensor'
        
        # Map to APSIM variable names and calculate missing variables
        if 'temperature' in daily_sensor.columns:
            daily_sensor['maxt'] = daily_sensor['temperature']
            daily_sensor['mint'] = daily_sensor['temperature']  # For sensors, use same temp for min/max
            daily_sensor['tav'] = daily_sensor['temperature']   # Mean temp same as reading
        
        if 'humidity' in daily_sensor.columns:
            daily_sensor['rh'] = daily_sensor['humidity']
        
        # Calculate vapor pressure from temperature and humidity
        if 'temperature' in daily_sensor.columns and 'humidity' in daily_sensor.columns:
            T = daily_sensor['temperature']
            RH = daily_sensor['humidity']
            # Saturation vapor pressure (kPa)
            es = 0.6108 * np.exp((17.27 * T) / (T + 237.3))
            # Actual vapor pressure (kPa then convert to hPa)
            daily_sensor['vp'] = (es * RH / 100) * 10
        
        # Add default values for missing APSIM variables
        apsim_variables = ['radn', 'rain', 'wind']
        for var in apsim_variables:
            if var not in daily_sensor.columns:
                if var == 'radn':
                    daily_sensor['radn'] = 15.0  # Default solar radiation
                elif var == 'rain':
                    daily_sensor['rain'] = 0.0   # Default no rain
                elif var == 'wind':
                    daily_sensor['wind'] = 2.0   # Default wind speed
        
        # Ensure all required APSIM variables are present
        required_columns = ['date', 'radn', 'maxt', 'mint', 'rain', 'wind', 'vp', 'rh', 'tav', 'source']
        for col in required_columns:
            if col not in daily_sensor.columns:
                logger.warning(f"Missing column {col} in sensor data, adding default")
                if col == 'radn':
                    daily_sensor[col] = 15.0
                elif col == 'maxt':
                    daily_sensor[col] = 25.0
                elif col == 'mint':
                    daily_sensor[col] = 25.0
                elif col == 'rain':
                    daily_sensor[col] = 0.0
                elif col == 'wind':
                    daily_sensor[col] = 2.0
                elif col == 'vp':
                    daily_sensor[col] = 17.0
                elif col == 'rh':
                    daily_sensor[col] = 70.0
                elif col == 'tav':
                    daily_sensor[col] = 25.0
        
        # Round all values to 1 decimal place
        for col in ['radn', 'maxt', 'mint', 'rain', 'wind', 'vp', 'rh', 'tav']:
            if col in daily_sensor.columns:
                daily_sensor[col] = daily_sensor[col].round(1)
        
        logger.info(f"Sensor: Processed {len(daily_sensor)} daily records")
        logger.info(f"Sensor data columns: {list(daily_sensor.columns)}")
        
        save_sensor_data(daily_sensor, logger)
        
        return daily_sensor
        
    except Exception as e:
        logger.error(f"Sensor data processing failed: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return pd.DataFrame()

# =============================================================================
# ERA5 DATA FUNCTIONS
# =============================================================================

def load_era5_historical_data(logger) -> pd.DataFrame:
    """Load and clean ERA5 historical data"""
    try:
        logger.info("Loading ERA5 historical data...")
        
        # Look for ERA5 files
        era5_files = list(ERA5_PROCESSED_DIR.glob("*.csv"))
        if not era5_files:
            logger.warning("No ERA5 historical files found")
            return pd.DataFrame()
        
        # Use the most recent file
        era5_file = max(era5_files, key=os.path.getctime)
        
        logger.info(f"Loading ERA5 from: {era5_file}")
        
        df = pd.read_csv(era5_file)
        df['date'] = pd.to_datetime(df['date'])
        
        # Replace -999 with NaN
        df = df.replace(-999, np.nan)
        
        # Ensure required columns
        required_cols = ['maxt', 'mint', 'rain', 'radn', 'wind', 'vp', 'rh']
        for col in required_cols:
            if col not in df.columns:
                if col == 'maxt':
                    df['maxt'] = 28.0
                elif col == 'mint':
                    df['mint'] = 16.0
                elif col == 'rain':
                    df['rain'] = 0.0
                elif col == 'radn':
                    df['radn'] = 15.0
                elif col == 'wind':
                    df['wind'] = 2.0
                elif col == 'vp':
                    df['vp'] = 17.0
                elif col == 'rh':
                    df['rh'] = 70.0
        
        # Calculate tav
        df['tav'] = (df['maxt'] + df['mint']) / 2
        df['source'] = 'era5'
        
        logger.info(f"ERA5: Loaded {len(df)} historical records")
        
        return df
        
    except Exception as e:
        logger.error(f"ERA5 data loading failed: {e}")
        return pd.DataFrame()

# =============================================================================
# OPEN-METEO DATA FUNCTIONS
# =============================================================================

def fetch_openmeteo_correct(logger) -> pd.DataFrame:
    """Fetch Open-Meteo data using their recommended client setup"""
    try:
        logger.info("Fetching Open-Meteo data with correct API client...")
        
        # Setup the Open-Meteo API client with cache and retry on error
        cache_session = requests_cache.CachedSession('.cache', expire_after=3600)
        retry_session = retry(cache_session, retries=5, backoff_factor=0.2)
        client = openmeteo_requests.Client(session=retry_session)
        
        # Make the API request with ALL required parameters
        url = "https://api.open-meteo.com/v1/forecast"
        params = {
            "latitude": LATITUDE,
            "longitude": LONGITUDE,
            "daily": [
                "temperature_2m_max",
                "temperature_2m_min", 
                "precipitation_sum",
                "shortwave_radiation_sum",
                "wind_speed_10m_max",
                "relative_humidity_2m_mean"
            ],
            "timezone": "Africa/Nairobi",
            "past_days": 7,  # Get past 7 days + forecast
            "forecast_days": 7  # Get 7-day forecast
        }
        
        logger.info(f"API Parameters: {params}")
        
        responses = client.weather_api(url, params=params)
        response = responses[0]
        
        logger.info(f"Coordinates: {response.Latitude()}N {response.Longitude()}E")
        logger.info(f"Elevation: {response.Elevation()} m asl")
        logger.info(f"Timezone: {response.Timezone()} ({response.TimezoneAbbreviation()})")
        
        # Process daily data
        daily = response.Daily()
        daily_time = pd.date_range(
            start=pd.to_datetime(daily.Time(), unit="s", utc=True),
            end=pd.to_datetime(daily.TimeEnd(), unit="s", utc=True),
            freq=pd.Timedelta(seconds=daily.Interval()),
            inclusive="left"
        )
        
        # Extract all daily variables
        daily_data = {
            "date": daily_time,
            "maxt": daily.Variables(0).ValuesAsNumpy(),  # temperature_2m_max
            "mint": daily.Variables(1).ValuesAsNumpy(),  # temperature_2m_min
            "rain": daily.Variables(2).ValuesAsNumpy(),  # precipitation_sum
            "radn": daily.Variables(3).ValuesAsNumpy(),  # shortwave_radiation_sum
            "wind": daily.Variables(4).ValuesAsNumpy(),  # wind_speed_10m_max
            "rh": daily.Variables(5).ValuesAsNumpy(),    # relative_humidity_2m_mean
        }
        
        df = pd.DataFrame(daily_data)
        
        # Convert date to timezone-naive and set to date only
        df['date'] = df['date'].dt.tz_localize(None).dt.date
        df['date'] = pd.to_datetime(df['date'])
        
        # Calculate APSIM variables
        df = calculate_apsim_variables(df, logger)
        df['source'] = 'openmeteo_correct'
        
        logger.info(f"Successfully fetched {len(df)} daily records")
        logger.info(f"Date range: {df['date'].min().date()} to {df['date'].max().date()}")
        
        # SAVE THE DATA
        save_openmeteo_data(df, logger)
        
        return df
        
    except Exception as e:
        logger.error(f"Open-Meteo correct fetch failed: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return pd.DataFrame()

def fetch_hourly_rain_data(logger) -> pd.DataFrame:
    """Fetch hourly rain data to verify daily totals"""
    try:
        logger.info("Fetching hourly rain data for verification...")
        
        # Setup client
        cache_session = requests_cache.CachedSession('.cache', expire_after=3600)
        retry_session = retry(cache_session, retries=5, backoff_factor=0.2)
        client = openmeteo_requests.Client(session=retry_session)
        
        url = "https://api.open-meteo.com/v1/forecast"
        params = {
            "latitude": LATITUDE,
            "longitude": LONGITUDE,
            "hourly": "rain",
            "past_days": 7,
            "forecast_days": 7,
            "timezone": "Africa/Nairobi"
        }
        
        responses = client.weather_api(url, params=params)
        response = responses[0]
        
        # Process hourly data
        hourly = response.Hourly()
        hourly_time = pd.date_range(
            start=pd.to_datetime(hourly.Time(), unit="s", utc=True),
            end=pd.to_datetime(hourly.TimeEnd(), unit="s", utc=True),
            freq=pd.Timedelta(seconds=hourly.Interval()),
            inclusive="left"
        )
        
        hourly_rain = hourly.Variables(0).ValuesAsNumpy()
        
        hourly_data = pd.DataFrame({
            "datetime": hourly_time,
            "rain_hourly": hourly_rain
        })
        
        # Convert to daily totals
        hourly_data['date'] = hourly_data['datetime'].dt.tz_localize(None).dt.date
        daily_rain = hourly_data.groupby('date')['rain_hourly'].sum().reset_index()
        daily_rain['date'] = pd.to_datetime(daily_rain['date'])
        
        logger.info(f"Hourly data: {len(hourly_data)} records")
        logger.info(f"Daily rain from hourly: {len(daily_rain)} days")
        
        return daily_rain
        
    except Exception as e:
        logger.error(f"Hourly rain fetch failed: {e}")
        return pd.DataFrame()

def verify_openmeteo_rainfall(openmeteo_data: pd.DataFrame, logger) -> pd.DataFrame:
    """Verify and correct Open-Meteo rainfall data"""
    try:
        if openmeteo_data.empty:
            return openmeteo_data
        
        # Get hourly data for verification
        hourly_daily = fetch_hourly_rain_data(logger)
        
        if not hourly_daily.empty:
            # Compare daily rain totals
            comparison = pd.merge(
                openmeteo_data[['date', 'rain']], 
                hourly_daily[['date', 'rain_hourly']], 
                on='date', 
                how='left'
            )
            
            comparison['difference'] = comparison['rain'] - comparison['rain_hourly']
            comparison['difference_abs'] = abs(comparison['difference'])
            
            logger.info("Rainfall comparison (daily vs hourly sum):")
            for _, row in comparison.iterrows():
                logger.info(f"  {row['date'].date()}: Daily={row['rain']:.1f}mm, "
                           f"HourlySum={row['rain_hourly']:.1f}mm, Diff={row['difference']:.1f}mm")
            
            # If differences are large, use hourly sums
            large_diff = comparison['difference_abs'] > 2.0
            if large_diff.any():
                logger.warning(f"Large rainfall differences found on {large_diff.sum()} days")
                # Use hourly sums where available
                corrected_data = openmeteo_data.copy()
                for idx, row in comparison.iterrows():
                    if not pd.isna(row['rain_hourly']) and abs(row['difference']) > 2.0:
                        original = corrected_data.loc[idx, 'rain']
                        corrected_data.loc[idx, 'rain'] = row['rain_hourly']
                        logger.info(f"Corrected rainfall: {original:.1f}mm -> {row['rain_hourly']:.1f}mm "
                                   f"on {row['date'].date()}")
                return corrected_data
        
        return openmeteo_data
        
    except Exception as e:
        logger.error(f"Rainfall verification failed: {e}")
        return openmeteo_data

# =============================================================================
# APSIM VARIABLE CALCULATION
# =============================================================================

def calculate_apsim_variables(df: pd.DataFrame, logger) -> pd.DataFrame:
    """Calculate all required APSIM meteorological variables"""
    try:
        # Calculate mean temperature
        df['tav'] = (df['maxt'] + df['mint']) / 2
        
        # Calculate vapor pressure (vp) in hPa
        Tmax = df['maxt']
        Tmin = df['mint']
        
        # Saturation vapor pressure at max temperature (kPa)
        es_max = 0.6108 * np.exp((17.27 * Tmax) / (Tmax + 237.3))
        # Saturation vapor pressure at min temperature (kPa)
        es_min = 0.6108 * np.exp((17.27 * Tmin) / (Tmin + 237.3))
        # Mean saturation vapor pressure (kPa)
        es_mean = (es_max + es_min) / 2
        
        # Convert relative humidity to actual vapor pressure (kPa then to hPa)
        if 'rh' in df.columns:
            df['vp'] = (es_mean * df['rh'] / 100) * 10  # Convert kPa to hPa
        else:
            df['vp'] = 17.0
        
        # Ensure all required APSIM variables are present
        apsim_variables = ['radn', 'maxt', 'mint', 'rain', 'wind', 'vp', 'rh', 'tav']
        
        for var in apsim_variables:
            if var not in df.columns:
                logger.warning(f"Missing APSIM variable: {var}, filling with default")
                if var == 'radn':
                    df[var] = 15.0
                elif var == 'maxt':
                    df[var] = 28.0
                elif var == 'mint':
                    df[var] = 16.0
                elif var == 'rain':
                    df[var] = 0.0
                elif var == 'wind':
                    df[var] = 2.0
                elif var == 'vp':
                    df[var] = 17.0
                elif var == 'rh':
                    df[var] = 70.0
                elif var == 'tav':
                    df[var] = (df['maxt'] + df['mint']) / 2
        
        # Apply realistic bounds for Siaya
        df['maxt'] = df['maxt'].clip(20, 35)
        df['mint'] = df['mint'].clip(15, 25)
        df['rain'] = df['rain'].clip(0, 50)
        df['radn'] = df['radn'].clip(5, 30)
        df['wind'] = df['wind'].clip(0.5, 15)
        df['rh'] = df['rh'].clip(40, 95)
        df['vp'] = df['vp'].clip(10, 30)
        df['tav'] = df['tav'].clip(18, 30)
        
        # Round all values to 1 decimal place
        for var in apsim_variables:
            df[var] = df[var].round(1)
        
        return df
        
    except Exception as e:
        logger.error(f"APSIM variable calculation failed: {e}")
        return df

# =============================================================================
# DATA INTEGRATION
# =============================================================================

def integrate_all_sources(sensor_data: pd.DataFrame, era5_data: pd.DataFrame, openmeteo_data: pd.DataFrame, logger) -> pd.DataFrame:
    """Integrate all data sources with complete APSIM variable set"""
    try:
        logger.info("Integrating all data sources...")
        
        today = datetime.now().date()
        
        # Define the complete standard column order for APSIM
        apsim_columns = ['date', 'radn', 'maxt', 'mint', 'rain', 'wind', 'vp', 'rh', 'tav', 'source']
        
        processed_datasets = []
        
        # 1. Process ERA5 data
        if not era5_data.empty:
            era5_clean = era5_data.copy()
            # Ensure all standard columns exist
            for col in apsim_columns:
                if col not in era5_clean.columns and col != 'source':
                    era5_clean[col] = np.nan
            
            era5_clean = era5_clean[apsim_columns]
            processed_datasets.append(era5_clean)
            logger.info(f"ERA5 data: {len(era5_clean)} records")
        
        # 2. Process Open-Meteo data
        if not openmeteo_data.empty:
            om_clean = openmeteo_data.copy()
            # Ensure all standard columns exist
            for col in apsim_columns:
                if col not in om_clean.columns and col != 'source':
                    om_clean[col] = np.nan
            
            om_clean = om_clean[apsim_columns]
            processed_datasets.append(om_clean)
            logger.info(f"Open-Meteo data: {len(om_clean)} records")
        
        # 3. Process Sensor data
        if not sensor_data.empty:
            sensor_clean = sensor_data.copy()
            # Ensure all standard columns exist
            for col in apsim_columns:
                if col not in sensor_clean.columns and col != 'source':
                    sensor_clean[col] = np.nan
            
            sensor_clean = sensor_clean[apsim_columns]
            processed_datasets.append(sensor_clean)
            logger.info(f"Sensor data: {len(sensor_clean)} records")
        
        # Combine all datasets
        if processed_datasets:
            combined_data = pd.concat(processed_datasets, ignore_index=True)
        else:
            logger.error("No data available for integration")
            return pd.DataFrame()
        
        # Remove duplicates, keeping the most recent source (Open-Meteo > Sensor > ERA5)
        source_priority = {'openmeteo_correct': 1, 'sensor': 2, 'era5': 3}
        combined_data['priority'] = combined_data['source'].map(source_priority)
        combined_data = combined_data.sort_values(['date', 'priority'])
        combined_data = combined_data.drop_duplicates(subset=['date'], keep='first')
        combined_data = combined_data.drop('priority', axis=1)
        
        # Sort by date
        combined_data = combined_data.sort_values('date').reset_index(drop=True)
        
        logger.info(f"Integration complete: {len(combined_data)} total records")
        logger.info(f"Date range: {combined_data['date'].min().date()} to {combined_data['date'].max().date()}")
        
        return combined_data[apsim_columns]
        
    except Exception as e:
        logger.error(f"Data integration failed: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return pd.DataFrame()

# =============================================================================
# .MET FILE GENERATION
# =============================================================================

def generate_met_file(final_data: pd.DataFrame, historical_data: pd.DataFrame, logger) -> str:
    """Generate APSIM .met file content"""
    
    # Calculate TAV and AMP from historical data
    tav, amp = calculate_tav_amp(historical_data, logger)
    
    header = f"""[weather.met.weather]
!station number = 999999
!station name = SIAYA WEATHER STATION
latitude = {LATITUDE:.6f}  (DECIMAL DEGREES)
longitude = {LONGITUDE:.6f}  (DECIMAL DEGREES)
tav = {tav:.2f} (oC) ! annual average ambient temperature
amp = {amp:.2f} (oC) ! annual amplitude in mean monthly temperature
!Data sources: ERA5 + Open-Meteo + Sensor
!Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
!Records: {len(final_data)} from {final_data['date'].min().date()} to {final_data['date'].max().date()}
!
year  day   radn   maxt   mint   rain    vp     wind    rh    tav    code
 ()   ()  (MJ/m^2) (oC)   (oC)   (mm)   (hPa)  (m/s)   (%)   (oC)    ()
"""
    
    data_lines = []
    for _, row in final_data.iterrows():
        year = row['date'].year
        day_of_year = row['date'].timetuple().tm_yday
        
        line = f"{year:4d} {day_of_year:3d} {row['radn']:6.1f} {row['maxt']:6.1f} {row['mint']:6.1f} {row['rain']:6.1f} " \
               f"{row['vp']:6.1f} {row['wind']:6.1f} {row['rh']:6.1f} {row['tav']:6.1f} 300070"
        data_lines.append(line)
    
    return header + "\n".join(data_lines)

def calculate_tav_amp(historical_data: pd.DataFrame, logger) -> tuple:
    """Calculate TAV and AMP for APSIM header"""
    if historical_data.empty:
        return 25.0, 5.0
    
    try:
        one_year_ago = datetime.now().date() - timedelta(days=365)
        historical_recent = historical_data[historical_data['date'].dt.date >= one_year_ago]
        
        if historical_recent.empty:
            return 25.0, 5.0
        
        historical_recent['tmean'] = (historical_recent['maxt'] + historical_recent['mint']) / 2
        monthly_means = historical_recent.groupby(historical_recent['date'].dt.month)['tmean'].mean()
        
        tav = monthly_means.mean()
        amp = monthly_means.max() - monthly_means.min()
        
        logger.info(f"Calculated TAV: {tav:.2f}, AMP: {amp:.2f}")
        
        return round(tav, 2), round(amp, 2)
        
    except Exception as e:
        logger.error(f"TAV/AMP calculation error: {e}")
        return 25.0, 5.0

def create_met_files(final_data: pd.DataFrame, historical_data: pd.DataFrame, logger):
    """Create .met files"""
    try:
        logger.info("Generating APSIM .met files...")
        
        met_content = generate_met_file(final_data, historical_data, logger)
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        met_filename = f"siaya_weather_{timestamp}.met"
        met_filepath = OUTPUT_DIR / met_filename
        
        with open(met_filepath, 'w') as f:
            f.write(met_content)
        
        latest_met_path = OUTPUT_DIR / "siaya_weather_latest.met"
        with open(latest_met_path, 'w') as f:
            f.write(met_content)
        
        # SAVE FINAL DATA
        save_final_integrated_data(final_data, logger)
        
        logger.info(f"APSIM .met file created: {met_filepath}")
        
        return met_filepath
        
    except Exception as e:
        logger.error(f".met file creation failed: {e}")
        return None

# =============================================================================
# MAIN PIPELINE
# =============================================================================

def main():
    """Main function"""
    logger, log_file = setup_logging()
    
    print("COMPLETE WEATHER PIPELINE - ALL DATA SOURCES")
    print(f"Location: {LATITUDE:.6f}N, {LONGITUDE:.6f}E")
    print(f"Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print()
    
    try:
        # Load all data sources
        logger.info("Loading all data sources...")
        
        sensor_data = load_sensor_data_comprehensive(logger)
        era5_data = load_era5_historical_data(logger)
        openmeteo_data = fetch_openmeteo_correct(logger)
        
        # Verify and correct Open-Meteo rainfall
        openmeteo_data = verify_openmeteo_rainfall(openmeteo_data, logger)
        
        logger.info("DATA SUMMARY:")
        logger.info(f"  ERA5 Historical: {len(era5_data)} records")
        logger.info(f"  Sensor Data: {len(sensor_data)} records")
        logger.info(f"  Open-Meteo: {len(openmeteo_data)} records")
        
        # Check if we have any data
        if era5_data.empty and openmeteo_data.empty and sensor_data.empty:
            logger.error("No data available from any source!")
            return False
        
        # Integrate all sources
        final_data = integrate_all_sources(sensor_data, era5_data, openmeteo_data, logger)
        
        if final_data.empty:
            logger.error("No data available after integration")
            return False
        
        # Use ERA5 as historical data for TAV/AMP calculation
        historical_data = era5_data if not era5_data.empty else final_data
        
        # Create .met file
        met_file = create_met_files(final_data, historical_data, logger)
        
        if met_file:
            print(f"\nSUCCESS: Complete weather pipeline finished!")
            print(f"MET file: {OUTPUT_DIR / 'siaya_weather_latest.met'}")
            print(f"Total records: {len(final_data)} days")
            print(f"Date range: {final_data['date'].min().date()} to {final_data['date'].max().date()}")
            
            # Show data sources used
            sources_used = final_data['source'].value_counts()
            print(f"Data sources: {dict(sources_used)}")
            
            return True
        else:
            logger.error("Failed to create .met file")
            return False
        
    except Exception as e:
        logger.error(f"Main execution failed: {e}")
        print(f"\nCRITICAL ERROR: {e}")
        return False

if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)