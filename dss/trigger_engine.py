# trigger_engine.py

import pandas as pd
from datetime import datetime, timedelta
import logging
from config import WEATHER_PATHS, SIMULATION_CONFIG

logger = logging.getLogger(__name__)

class TriggerEngine:
    def __init__(self, weather_db_path, forecast_csv_path):
        self.weather_db_path = weather_db_path
        self.forecast_csv_path = forecast_csv_path
        
        # Define trigger conditions based on TOTAL rainfall in period
        self.trigger_patterns = {
            '32-34mm_2days': {'min_mm': 32.0, 'max_mm': 34.0, 'days': 2},
            '30-45mm_3days': {'min_mm': 30.0, 'max_mm': 45.0, 'days': 3}
        }
        
        # Re-trigger patterns for failed verifications
        self.retrigger_patterns = {
            '40-52mm_4days': {'min_mm': 40.0, 'max_mm': 52.0, 'days': 4},
            '25-35mm_5days': {'min_mm': 25.0, 'max_mm': 35.0, 'days': 5}
        }

    def get_weather_data(self, start_date, end_date, data_type='forecast'):
        """Get weather data for date range with proper decimal handling"""
        try:
            if data_type == 'forecast':
                file_path = self.forecast_csv_path
            else:
                file_path = self.weather_db_path
            
            # Read with explicit dtype for rain columns to handle decimals
            df = pd.read_csv(file_path)
            if 'date' not in df.columns:
                logger.error("Weather data missing 'date' column")
                return pd.DataFrame()
            
            df['date'] = pd.to_datetime(df['date'])
            
            # Convert input dates
            if isinstance(start_date, datetime):
                start_dt = start_date
            else:
                start_dt = datetime.combine(start_date, datetime.min.time())
                
            if isinstance(end_date, datetime):
                end_dt = end_date
            else:
                end_dt = datetime.combine(end_date, datetime.min.time())
            
            mask = (df['date'] >= start_dt) & (df['date'] <= end_dt)
            filtered_df = df.loc[mask].copy()
            
            # Ensure rain columns are treated as floats
            rain_columns = ['rain', 'forecast_rain', 'actual_rain']
            for col in rain_columns:
                if col in filtered_df.columns:
                    filtered_df[col] = pd.to_numeric(filtered_df[col], errors='coerce').fillna(0.0)
            
            logger.info(f"Weather data loaded: {len(filtered_df)} records from {start_dt.date()} to {end_dt.date()}")
            
            # Log the rain data for debugging
            rain_column = self.get_rain_column(filtered_df)
            if rain_column and not filtered_df.empty:
                rain_data = list(zip(filtered_df['date'].dt.strftime('%Y-%m-%d').tolist(), 
                                   filtered_df[rain_column].tolist()))
                logger.info(f"Rain data: {rain_data}")
                total_rain = filtered_df[rain_column].sum()
                logger.info(f"Total rain in period: {total_rain:.2f}mm")
            
            return filtered_df
        except Exception as e:
            logger.error(f"Error getting weather data: {e}")
            return pd.DataFrame()

    def get_rain_column(self, data):
        """Find the appropriate rain column in the data"""
        if 'forecast_rain' in data.columns:
            return 'forecast_rain'
        elif 'actual_rain' in data.columns:
            return 'actual_rain'
        elif 'rain' in data.columns:
            return 'rain'
        else:
            logger.error(f"No rain column found. Available: {list(data.columns)}")
            return None

    def check_total_rainfall_pattern(self, data, pattern, current_date):
        """Check for total rainfall in period"""
        min_mm = float(pattern['min_mm'])
        max_mm = float(pattern['max_mm'])
        days_required = pattern['days']
        
        rain_column = self.get_rain_column(data)
        if not rain_column:
            logger.error("No rain column found for pattern checking")
            return None
        
        if len(data) < days_required:
            logger.debug(f"Not enough data: {len(data)} records, need {days_required}")
            return None
        
        logger.info(f"Checking {days_required}-day pattern for range {min_mm}-{max_mm}mm")
        
        # Check all possible windows of the required days
        for i in range(len(data) - days_required + 1):
            window = data.iloc[i:i + days_required]
            
            # Verify consecutive dates
            date_diffs = []
            for j in range(1, len(window)):
                diff = (window.iloc[j]['date'] - window.iloc[j-1]['date']).days
                date_diffs.append(diff)
            
            # Allow consecutive dates (diff == 1)
            if all(diff == 1 for diff in date_diffs):
                # Calculate total rainfall in the window
                rain_values = window[rain_column].values
                total_rain = float(sum(rain_values))
                
                # Use tolerance for float comparisons
                if min_mm <= total_rain <= max_mm:
                    start_date = window.iloc[0]['date']
                    end_date = window.iloc[-1]['date']
                    
                    # Sowing date is the day AFTER the rain period ends
                    sowing_date = end_date + timedelta(days=1)
                    
                    logger.info(f"? PATTERN DETECTED: {min_mm}-{max_mm}mm_{days_required}days")
                    logger.info(f"   Total rain: {total_rain:.2f}mm from {start_date.date()} to {end_date.date()}")
                    logger.info(f"   Rain values: {rain_values}")
                    logger.info(f"   Sowing date: {sowing_date.date()}")
                    
                    return {
                        'pattern_name': f"{min_mm}-{max_mm}mm_{days_required}days",
                        'start_date': start_date,
                        'end_date': end_date,
                        'sowing_date': sowing_date,
                        'rain_amount': total_rain,
                        'rain_days': days_required,
                        'trigger_data': window.to_dict('records'),
                        'event_sim_date': current_date.strftime('%Y-%m-%d')
                    }
                else:
                    logger.debug(f"Window {i}: Total rain {total_rain:.2f}mm not in range [{min_mm}, {max_mm}]")
        
        logger.info(f"? No {min_mm}-{max_mm}mm_{days_required}days pattern found in {len(data)} days of data")
        return None

    def detect_initial_triggers(self, current_date):
        """Detect triggers using forecast data"""
        if isinstance(current_date, datetime):
            start_date = current_date
        else:
            start_date = datetime.combine(current_date, datetime.min.time())
            
        # Look ahead for the maximum window we need
        end_date = start_date + timedelta(days=4)  # Look 5 days ahead to catch all patterns
        
        forecast_data = self.get_weather_data(start_date, end_date, 'forecast')
        
        if forecast_data.empty:
            logger.warning(f"No forecast data for {start_date.date()} to {end_date.date()}")
            return []
        
        logger.info(f"?? Checking triggers from {start_date.date()} to {end_date.date()} with {len(forecast_data)} records")
        
        triggers = []
        
        # Check both 2-day and 3-day patterns
        for pattern_name, pattern in self.trigger_patterns.items():
            logger.info(f"Checking pattern: {pattern_name}")
            trigger = self.check_total_rainfall_pattern(forecast_data, pattern, current_date)
            if trigger:
                triggers.append(trigger)
                logger.info(f"? TRIGGER DETECTED: {pattern_name}")
            else:
                logger.info(f"? No trigger for: {pattern_name}")
        
        logger.info(f"Total triggers detected: {len(triggers)}")
        return triggers

    def verify_trigger_conditions(self, trigger, verification_date):
        """SIMPLIFIED VERIFICATION: Just check if we have enough rain in the actual data"""
        try:
            if isinstance(verification_date, datetime):
                verification_dt = verification_date
            else:
                verification_dt = datetime.combine(verification_date, datetime.min.time())
            
            # Use the original trigger dates
            start_date = trigger['start_date']
            end_date = trigger['end_date']
            pattern_name = trigger['pattern_name']
            
            logger.info(f"?? VERIFYING trigger: {pattern_name}")
            logger.info(f"   Original period: {start_date.date()} to {end_date.date()}")
            logger.info(f"   Verification date: {verification_dt.date()}")
            
            # Get ACTUAL weather data for the original trigger period
            actual_data = self.get_weather_data(start_date, end_date, 'actual')
            
            if actual_data.empty:
                logger.warning(f"? No actual data for verification period {start_date.date()} to {end_date.date()}")
                return False
            
            # Log actual rain values
            rain_column = self.get_rain_column(actual_data)
            if not rain_column:
                logger.error("No rain column found in actual data")
                return False
                
            rain_values = actual_data[rain_column].tolist()
            dates = actual_data['date'].dt.strftime('%Y-%m-%d').tolist()
            total_rain = float(sum(rain_values))
            
            logger.info(f"   Actual rain data: {list(zip(dates, rain_values))}")
            logger.info(f"   Actual total rain: {total_rain:.2f}mm")
            
            # Determine expected range based on pattern
            if '32-34mm_2days' in pattern_name:
                expected_min, expected_max = 32.0, 34.0
            elif '30-45mm_3days' in pattern_name:
                expected_min, expected_max = 30.0, 45.0
            elif '40-52mm_4days' in pattern_name:
                expected_min, expected_max = 40.0, 52.0
            elif '25-35mm_5days' in pattern_name:
                expected_min, expected_max = 25.0, 35.0
            else:
                logger.error(f"Unknown pattern for verification: {pattern_name}")
                return False
            
            # SIMPLIFIED: Just check if total rain is within expected range
            # Don't require exact same pattern, just enough rain in the period
            if expected_min <= total_rain <= expected_max:
                logger.info(f"? VERIFICATION PASSED: {pattern_name}")
                logger.info(f"   Expected: {expected_min}-{expected_max}mm, Actual: {total_rain:.2f}mm")
                return True
            else:
                logger.info(f"? VERIFICATION FAILED: {pattern_name}")
                logger.info(f"   Expected: {expected_min}-{expected_max}mm, Actual: {total_rain:.2f}mm")
                return False
                
        except Exception as e:
            logger.error(f"? Error in verification: {e}")
            return False

    def normalize_date(self, date_obj):
        """Normalize date to datetime.date"""
        try:
            if isinstance(date_obj, pd.Timestamp):
                return date_obj.date()
            elif isinstance(date_obj, datetime):
                return date_obj.date()
            elif isinstance(date_obj, str):
                return datetime.strptime(date_obj, '%Y-%m-%d').date()
            else:
                return date_obj
        except Exception as e:
            logger.error(f"Error normalizing date {date_obj}: {e}")
            return None

    def reanalyze_after_failure(self, original_trigger, current_date):
        """Re-analyze for new triggers after failure"""
        try:
            current_date_normalized = self.normalize_date(current_date)
            
            if not current_date_normalized:
                logger.error("Failed to normalize current date")
                return None
            
            logger.info(f"?? Re-analyzing for new triggers from {current_date_normalized}")
            
            # For re-trigger, look further ahead
            analysis_start = current_date_normalized
            analysis_end = analysis_start + timedelta(days=6)  # 7-day window to catch 5-day patterns
            
            forecast_data = self.get_weather_data(analysis_start, analysis_end, 'forecast')
            
            if forecast_data.empty:
                logger.warning(f"No forecast data for re-analysis period {analysis_start} to {analysis_end}")
                return None
            
            logger.info(f"Re-analysis data: {len(forecast_data)} records from {analysis_start} to {analysis_end}")
            
            # Check re-trigger patterns (4-day and 5-day windows)
            new_triggers = []
            for pattern_name, pattern in self.retrigger_patterns.items():
                logger.info(f"Re-analysis checking pattern: {pattern_name}")
                trigger = self.check_total_rainfall_pattern(forecast_data, pattern, current_date)
                if trigger:
                    new_triggers.append(trigger)
                    logger.info(f"? Re-analysis found trigger: {pattern_name}")
                else:
                    logger.info(f"? Re-analysis no trigger for: {pattern_name}")
            
            if new_triggers:
                # Return the earliest sowing opportunity
                new_triggers.sort(key=lambda x: x['sowing_date'])
                logger.info(f"Re-analysis found {len(new_triggers)} new triggers")
                return new_triggers[0]
            else:
                logger.info("Re-analysis found no suitable triggers")
                return None
                
        except Exception as e:
            logger.error(f"Error in reanalyze_after_failure: {e}")
            return None

    def check_sowing_conditions(self, current_date):
        """Public method to check sowing conditions"""
        return self.detect_initial_triggers(current_date)