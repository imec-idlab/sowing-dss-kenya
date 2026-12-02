# -*- coding: utf-8 -*-
"""
Two-Year Forecast Generator - 2023-2024 ML-Informed Variant
Generates complete dataset for experimental use with real forecast patterns
"""

import requests
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import warnings
import os
warnings.filterwarnings('ignore')

# Configuration
LAT, LON = 0.0188, 34.3238
SITE_NAME = "SIAYA"

class TwoYearForecastGenerator:
    def __init__(self, lat, lon):
        self.lat = lat
        self.lon = lon
        self.learned_biases = {}
        
    def get_historical_actuals(self, start_date, end_date):
        """Get actual historical weather data for both years"""
        print(f"Downloading historical actual weather data from {start_date} to {end_date}...")
        
        url = "https://archive-api.open-meteo.com/v1/archive"
        
        params = {
            'latitude': self.lat,
            'longitude': self.lon,
            'start_date': start_date.strftime('%Y-%m-%d'),
            'end_date': end_date.strftime('%Y-%m-%d'),
            'daily': ['temperature_2m_max', 'temperature_2m_min', 'temperature_2m_mean',
                     'precipitation_sum', 'shortwave_radiation_sum', 'wind_speed_10m_max',
                     'relative_humidity_2m_mean'],
            'timezone': 'Africa/Nairobi'
        }
        
        try:
            print("Making historical data API request...")
            response = requests.get(url, params=params, timeout=30)
            print(f"Historical API response status: {response.status_code}")
            
            if response.status_code == 200:
                data = response.json()
                print("Historical data received, processing...")
                
                df = pd.DataFrame({
                    'date': pd.to_datetime(data['daily']['time']),
                    'tmax_actual': data['daily']['temperature_2m_max'],
                    'tmin_actual': data['daily']['temperature_2m_min'],
                    'tavg_actual': data['daily']['temperature_2m_mean'],
                    'rain_actual': data['daily']['precipitation_sum'],
                    'radn_actual': data['daily']['shortwave_radiation_sum'],
                    'wind_actual': data['daily']['wind_speed_10m_max'],
                    'rh_actual': data['daily']['relative_humidity_2m_mean']
                })
                
                # Remove rows with NaN values
                df_clean = df.dropna()
                print(f"Downloaded {len(df_clean)} days of historical actual data")
                return df_clean
            else:
                print(f"API Error: {response.status_code}")
                return None
                
        except Exception as e:
            print(f"Error downloading historical data: {e}")
            return None

    def get_90day_forecast_data(self):
        """Get 90 days of recent forecast data for pattern analysis"""
        print("Downloading 90-day forecast data from Open-Meteo...")
        
        end_date = datetime.now()
        start_date = end_date - timedelta(days=90)
        
        url = "https://api.open-meteo.com/v1/forecast"
        
        params = {
            'latitude': self.lat,
            'longitude': self.lon,
            'hourly': ['temperature_2m', 'relative_humidity_2m', 'precipitation', 
                      'wind_speed_10m', 'shortwave_radiation'],
            'past_days': 90,
            'forecast_days': 0,
            'timezone': 'Africa/Nairobi'
        }
        
        try:
            print("Making forecast API request...")
            response = requests.get(url, params=params, timeout=30)
            print(f"Forecast API response status: {response.status_code}")
            
            if response.status_code == 200:
                data = response.json()
                print("Forecast data received, processing...")
                
                hourly_data = data['hourly']
                df = pd.DataFrame({
                    'datetime': pd.to_datetime(hourly_data['time']),
                    'temperature': hourly_data['temperature_2m'],
                    'humidity': hourly_data['relative_humidity_2m'],
                    'precipitation': hourly_data['precipitation'],
                    'wind_speed': hourly_data['wind_speed_10m'],
                    'radiation': hourly_data['shortwave_radiation']
                })
                
                # Convert to daily data
                df['date'] = df['datetime'].dt.date
                daily_forecasts = df.groupby('date').agg({
                    'temperature': ['mean', 'min', 'max'],
                    'humidity': 'mean',
                    'precipitation': 'sum',
                    'wind_speed': 'mean',
                    'radiation': 'sum'
                }).reset_index()
                
                # Flatten column names
                daily_forecasts.columns = ['date', 'tavg_forecast', 'tmin_forecast', 'tmax_forecast', 
                                         'rh_forecast', 'rain_forecast', 'wind_forecast', 'radn_forecast']
                
                # Convert radiation from W/m2 to MJ/m2/day
                daily_forecasts['radn_forecast'] = daily_forecasts['radn_forecast'] * 0.0864
                
                # Ensure date is datetime type
                daily_forecasts['date'] = pd.to_datetime(daily_forecasts['date'])
                
                # Remove rows with NaN values
                daily_forecasts_clean = daily_forecasts.dropna()
                print(f"Processed {len(daily_forecasts_clean)} days of forecast data")
                return daily_forecasts_clean
            else:
                print(f"Forecast API Error: {response.status_code}")
                return None
                
        except Exception as e:
            print(f"Error downloading forecast data: {e}")
            return None

    def learn_forecast_biases(self):
        """Learn real forecast error patterns from 90-day data"""
        print("PHASE 1: Learning real forecast error patterns from 90-day data...")
        
        # Get recent forecasts and corresponding actuals
        recent_forecasts = self.get_90day_forecast_data()
        if recent_forecasts is None:
            print("Failed to get 90-day forecast data, using default biases")
            return self.set_default_biases()
            
        # Get actual data for the same period
        end_date = datetime.now()
        start_date = end_date - timedelta(days=90)
        historical_actuals_90day = self.get_historical_actuals(start_date, end_date)
        
        if historical_actuals_90day is None:
            print("Failed to get historical data for bias learning, using default biases")
            return self.set_default_biases()
        
        print(f"Forecast data columns: {recent_forecasts.columns.tolist()}")
        print(f"Actual data columns: {historical_actuals_90day.columns.tolist()}")
        
        # Merge forecasts with actuals
        merged_data = pd.merge(
            recent_forecasts, 
            historical_actuals_90day, 
            on='date', 
            how='inner'
        )
        
        print(f"Merged {len(merged_data)} days of overlapping data")
        print(f"Merged data columns: {merged_data.columns.tolist()}")
        
        if len(merged_data) == 0:
            print("No overlapping data for bias learning, using default biases")
            return self.set_default_biases()
        
        # Calculate actual forecast errors
        rainfall_errors = merged_data['rain_forecast'] - merged_data['rain_actual']
        temperature_errors = merged_data['tavg_forecast'] - merged_data['tavg_actual']
        radiation_errors = merged_data['radn_forecast'] - merged_data['radn_actual']
        
        # Learn error statistics
        self.learned_biases = {
            'rainfall': {
                'mean_bias': rainfall_errors.mean(),
                'std_bias': rainfall_errors.std(),
                'false_alarm_rate': len(merged_data[
                    (merged_data['rain_forecast'] > 0.1) & 
                    (merged_data['rain_actual'] == 0)
                ]) / len(merged_data),
                'miss_rate': len(merged_data[
                    (merged_data['rain_forecast'] == 0) & 
                    (merged_data['rain_actual'] > 0.1)
                ]) / len(merged_data)
            },
            'temperature': {
                'mean_bias': temperature_errors.mean(),
                'std_bias': temperature_errors.std()
            },
            'radiation': {
                'mean_bias': radiation_errors.mean(),
                'std_bias': radiation_errors.std()
            }
        }
        
        print("Learned forecast biases from real data:")
        print(f"  Rainfall: mean_bias={self.learned_biases['rainfall']['mean_bias']:.2f}, false_alarm_rate={self.learned_biases['rainfall']['false_alarm_rate']:.2f}")
        print(f"  Temperature: mean_bias={self.learned_biases['temperature']['mean_bias']:.2f}")
        print(f"  Radiation: mean_bias={self.learned_biases['radiation']['mean_bias']:.2f}")
        
        return True

    def set_default_biases(self):
        """Set reasonable default biases if learning fails"""
        self.learned_biases = {
            'rainfall': {
                'mean_bias': 1.5,
                'std_bias': 2.0,
                'false_alarm_rate': 0.15,
                'miss_rate': 0.10
            },
            'temperature': {
                'mean_bias': 0.3,
                'std_bias': 1.0
            },
            'radiation': {
                'mean_bias': -1.0,
                'std_bias': 2.0
            }
        }
        print("Using default forecast biases")
        return True

    def generate_ml_informed_forecast(self, actual_row):
        """Generate forecast using learned error patterns"""
        date = actual_row['date']
        
        # Apply learned biases
        rain_bias = np.random.normal(
            self.learned_biases['rainfall']['mean_bias'],
            self.learned_biases['rainfall']['std_bias']
        )
        
        temp_bias = np.random.normal(
            self.learned_biases['temperature']['mean_bias'],
            self.learned_biases['temperature']['std_bias']
        )
        
        radn_bias = np.random.normal(
            self.learned_biases['radiation']['mean_bias'],
            self.learned_biases['radiation']['std_bias']
        )
        
        # Generate forecast rainfall with false alarms
        if actual_row['rain_actual'] == 0:
            if np.random.random() < self.learned_biases['rainfall']['false_alarm_rate']:
                forecast_rain = max(0, rain_bias)
            else:
                forecast_rain = 0.0
        else:
            if np.random.random() < self.learned_biases['rainfall']['miss_rate']:
                forecast_rain = 0.0
            else:
                forecast_rain = max(0, actual_row['rain_actual'] + rain_bias)
        
        # Generate other forecasts with biases
        forecast_tavg = actual_row['tavg_actual'] + temp_bias
        forecast_radn = max(5.0, actual_row['radn_actual'] + radn_bias)
        
        # Calculate min/max temperatures
        forecast_tmin = max(14.0, forecast_tavg - np.random.uniform(3, 6))
        forecast_tmax = min(35.0, forecast_tavg + np.random.uniform(4, 8))
        
        # Humidity based on forecasted rain
        if forecast_rain > 5:
            base_rh = 75 + np.random.normal(0, 8)
        elif forecast_rain > 0:
            base_rh = 70 + np.random.normal(0, 10)
        else:
            base_rh = 65 + np.random.normal(0, 12)
        forecast_rh = max(30, min(95, base_rh))
        
        # Wind speed
        forecast_wind = max(0.5, np.random.exponential(1.5))
        
        return {
            'forecast_tavg': round(forecast_tavg, 1),
            'forecast_tmin': round(forecast_tmin, 1),
            'forecast_tmax': round(forecast_tmax, 1),
            'forecast_rain': round(forecast_rain, 1),
            'forecast_rh': round(forecast_rh, 1),
            'forecast_wind': round(forecast_wind, 1),
            'forecast_radn': round(forecast_radn, 1)
        }

    def generate_two_year_forecasts(self):
        """Generate 2 years of ML-informed forecasts (2023-2024)"""
        print("Generating 2-year ML-informed forecasts (2023-2024)...")
        
        # First learn forecast biases from real data
        if not self.learn_forecast_biases():
            return None
        
        # Get actual data for both years
        start_date = datetime(2023, 1, 1)
        end_date = datetime(2024, 12, 31)
        actual_data = self.get_historical_actuals(start_date, end_date)
        
        if actual_data is None:
            print("Failed to get historical data for 2023-2024")
            return None
        
        # Generate forecasts using learned patterns
        generated_forecasts = []
        
        for i, row in actual_data.iterrows():
            forecast = self.generate_ml_informed_forecast(row)
            
            generated_forecasts.append({
                'date': row['date'].strftime('%Y-%m-%d'),
                'forecast_tavg': forecast['forecast_tavg'],
                'forecast_tmin': forecast['forecast_tmin'],
                'forecast_tmax': forecast['forecast_tmax'],
                'forecast_rain': forecast['forecast_rain'],
                'forecast_rh': forecast['forecast_rh'],
                'forecast_wind': forecast['forecast_wind'],
                'forecast_radn': forecast['forecast_radn'],
                'actual_tavg': row['tavg_actual'],
                'actual_rain': row['rain_actual'],
                'actual_radn': row['radn_actual'],
                'actual_rh': row['rh_actual'],
                'actual_wind': row['wind_actual'],
                'year': row['date'].year,
                'variant': 'ml_informed',
                'source': 'learned_from_90day_forecasts'
            })
            
            # Progress indicator
            if i % 100 == 0:
                print(f"Generated {i}/{len(actual_data)} forecasts...")
        
        forecast_df = pd.DataFrame(generated_forecasts)
        print(f"Completed generating {len(forecast_df)} days of ML-informed forecasts")
        
        return forecast_df

    def save_complete_dataset(self, forecast_df, base_filename="siaya_ml_informed_2023_2024"):
        """Save complete dataset including all required files"""
        print("Saving complete dataset...")
        
        # Create new output folder with timestamp
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_dir = f"ml_forecast_data_{timestamp}"
        os.makedirs(output_dir, exist_ok=True)
        
        # 1. Save generated forecasts (main file)
        forecast_csv = f"{output_dir}/{base_filename}_generated_forecasts.csv"
        forecast_df.to_csv(forecast_csv, index=False)
        print(f"1. Saved generated forecasts: {forecast_csv}")
        
        # 2. Save learned bias information
        bias_info = {
            'learning_timestamp': timestamp,
            'data_source': 'OpenMeteo_90day_forecasts',
            'learned_biases': self.learned_biases
        }
        
        bias_df = pd.DataFrame([bias_info])
        bias_csv = f"{output_dir}/{base_filename}_learned_biases.csv"
        bias_df.to_csv(bias_csv, index=False)
        print(f"2. Saved learned biases: {bias_csv}")
        
        # 3. Save actual weather data
        actual_data = forecast_df[['date', 'actual_tavg', 'actual_rain', 'actual_radn', 'actual_rh', 'actual_wind', 'year']].copy()
        actual_csv = f"{output_dir}/{base_filename}_actual_weather.csv"
        actual_data.to_csv(actual_csv, index=False)
        print(f"3. Saved actual weather data: {actual_csv}")
        
        # 4. Create and save APSIM .met file for 2023-2024
        self.create_apsim_met_file(forecast_df, f"{output_dir}/{base_filename}")
        print(f"4. Created APSIM .met file: {output_dir}/{base_filename}.met")
        
        # 5. Save summary statistics
        self.save_summary_statistics(forecast_df, f"{output_dir}/{base_filename}_summary")
        print(f"5. Saved summary statistics")
        
        # 6. Save monthly analysis
        self.save_monthly_analysis(forecast_df, f"{output_dir}/{base_filename}_monthly")
        print(f"6. Saved monthly analysis")
        
        print(f"\nCOMPLETE DATASET SAVED TO: {output_dir}/")
        return output_dir

    def create_apsim_met_file(self, forecast_df, filename):
        """Create APSIM .met format file for the entire 2-year period"""
        with open(f"{filename}.met", 'w') as f:
            # Write header exactly as in the working file
            f.write("[weather.met.weather]\n")
            f.write(f"latitude = {self.lat:.2f}\n")
            f.write(f"longitude = {self.lon:.2f}\n")
            f.write("tav = 22.78 (oC) ! Annual average ambient temperature. Based on 1 Jan 2025 to 18 Sep 2025.\n")
            f.write("amp =  3.12 (oC) ! Annual amplitude in mean monthly temperature. Based on 1 Jan 2025 to 18 Sep 2025.\n")
            
            # Write column headers
            f.write("year  day radn  maxt   mint  rain    vp  wind   code\n")
            f.write("()   () (MJ/m^2) (oC)  (oC)  (mm) (hPa)  (m/s)    ()\n")
            
            # Write data for all years
            for _, row in forecast_df.iterrows():
                date = datetime.strptime(row['date'], '%Y-%m-%d')
                year = date.year
                day_of_year = date.timetuple().tm_yday
                
                # Calculate vapor pressure from relative humidity and temperature
                es = 6.112 * np.exp((17.67 * row['forecast_tavg']) / (row['forecast_tavg'] + 243.5))
                vp = (row['forecast_rh'] / 100) * es
                
                # Format exactly like the working file
                f.write(f"{year} {day_of_year:3d} {row['forecast_radn']:5.1f} {row['forecast_tmax']:5.1f} {row['forecast_tmin']:5.1f} "
                       f"{row['forecast_rain']:5.1f} {vp:5.1f} {row['forecast_wind']:5.1f} 300070\n")

    def save_summary_statistics(self, forecast_df, filename):
        """Save comprehensive summary statistics"""
        stats_data = []
        
        for year in [2023, 2024]:
            year_data = forecast_df[forecast_df['year'] == year]
            
            stats = {
                'year': year,
                'total_days': len(year_data),
                'forecast_rain_days': len(year_data[year_data['forecast_rain'] > 0.1]),
                'forecast_total_rain': year_data['forecast_rain'].sum(),
                'forecast_avg_radn': year_data['forecast_radn'].mean(),
                'forecast_avg_temp': year_data['forecast_tavg'].mean(),
                'actual_rain_days': len(year_data[year_data['actual_rain'] > 0.1]),
                'actual_total_rain': year_data['actual_rain'].sum(),
                'actual_avg_radn': year_data['actual_radn'].mean(),
                'actual_avg_temp': year_data['actual_tavg'].mean(),
                'rain_bias': year_data['forecast_rain'].sum() - year_data['actual_rain'].sum(),
                'temp_bias': year_data['forecast_tavg'].mean() - year_data['actual_tavg'].mean()
            }
            stats_data.append(stats)
        
        # Overall statistics
        overall_stats = {
            'year': '2023-2024',
            'total_days': len(forecast_df),
            'forecast_rain_days': len(forecast_df[forecast_df['forecast_rain'] > 0.1]),
            'forecast_total_rain': forecast_df['forecast_rain'].sum(),
            'forecast_avg_radn': forecast_df['forecast_radn'].mean(),
            'forecast_avg_temp': forecast_df['forecast_tavg'].mean(),
            'actual_rain_days': len(forecast_df[forecast_df['actual_rain'] > 0.1]),
            'actual_total_rain': forecast_df['actual_rain'].sum(),
            'actual_avg_radn': forecast_df['actual_radn'].mean(),
            'actual_avg_temp': forecast_df['actual_tavg'].mean(),
            'rain_bias': forecast_df['forecast_rain'].sum() - forecast_df['actual_rain'].sum(),
            'temp_bias': forecast_df['forecast_tavg'].mean() - forecast_df['actual_tavg'].mean()
        }
        stats_data.append(overall_stats)
        
        stats_df = pd.DataFrame(stats_data)
        stats_csv = f"{filename}_STATS.csv"
        stats_df.to_csv(stats_csv, index=False)

    def save_monthly_analysis(self, forecast_df, filename):
        """Save monthly analysis"""
        forecast_df['date'] = pd.to_datetime(forecast_df['date'])
        forecast_df['month'] = forecast_df['date'].dt.month
        forecast_df['year'] = forecast_df['date'].dt.year
        
        monthly_stats = forecast_df.groupby(['year', 'month']).agg({
            'forecast_rain': ['sum', 'count', lambda x: (x > 0.1).sum()],
            'actual_rain': ['sum', 'count', lambda x: (x > 0.1).sum()],
            'forecast_tavg': 'mean',
            'actual_tavg': 'mean',
            'forecast_radn': 'mean',
            'actual_radn': 'mean'
        }).round(2)
        
        monthly_stats.columns = ['forecast_rain_sum', 'days', 'forecast_rain_days',
                               'actual_rain_sum', 'actual_days', 'actual_rain_days',
                               'forecast_temp_avg', 'actual_temp_avg',
                               'forecast_radn_avg', 'actual_radn_avg']
        
        monthly_stats['forecast_rain_days_pct'] = (monthly_stats['forecast_rain_days'] / monthly_stats['days'] * 100).round(1)
        monthly_stats['actual_rain_days_pct'] = (monthly_stats['actual_rain_days'] / monthly_stats['actual_days'] * 100).round(1)
        monthly_stats['rain_bias'] = monthly_stats['forecast_rain_sum'] - monthly_stats['actual_rain_sum']
        
        monthly_stats.reset_index(inplace=True)
        
        monthly_csv = f"{filename}_ANALYSIS.csv"
        monthly_stats.to_csv(monthly_csv, index=False)

    def validate_dataset(self, forecast_df):
        """Validate the generated dataset"""
        print("\n" + "="*50)
        print("DATASET VALIDATION")
        print("="*50)
        
        print(f"Total days generated: {len(forecast_df)}")
        print(f"Years covered: {forecast_df['year'].unique()}")
        
        # Rainfall statistics
        forecast_rain_total = forecast_df['forecast_rain'].sum()
        actual_rain_total = forecast_df['actual_rain'].sum()
        rain_bias = forecast_rain_total - actual_rain_total
        
        print(f"\nRainfall Summary:")
        print(f"Forecast total: {forecast_rain_total:.1f} mm")
        print(f"Actual total: {actual_rain_total:.1f} mm")
        print(f"Bias: {rain_bias:.1f} mm ({rain_bias/actual_rain_total*100:.1f}%)")
        
        # Radiation validation
        avg_forecast_radn = forecast_df['forecast_radn'].mean()
        avg_actual_radn = forecast_df['actual_radn'].mean()
        
        print(f"\nRadiation Summary:")
        print(f"Forecast average: {avg_forecast_radn:.1f} MJ/m2")
        print(f"Actual average: {avg_actual_radn:.1f} MJ/m2")
        
        # Temperature validation
        avg_forecast_temp = forecast_df['forecast_tavg'].mean()
        avg_actual_temp = forecast_df['actual_tavg'].mean()
        
        print(f"\nTemperature Summary:")
        print(f"Forecast average: {avg_forecast_temp:.1f} C")
        print(f"Actual average: {avg_actual_temp:.1f} C")
        print(f"Temperature bias: {avg_forecast_temp - avg_actual_temp:.2f} C")
        
        # Print learned biases
        print(f"\nLearned Biases Applied:")
        print(f"Rainfall bias: {self.learned_biases['rainfall']['mean_bias']:.2f} mm")
        print(f"Temperature bias: {self.learned_biases['temperature']['mean_bias']:.2f} C")
        print(f"Radiation bias: {self.learned_biases['radiation']['mean_bias']:.2f} MJ/m2")

    def main_workflow(self):
        """Main workflow for generating 2-year dataset"""
        print("TWO-YEAR ML-INFORMED FORECAST GENERATOR")
        print("Generating complete dataset for 2023-2024 using real forecast patterns")
        print("="*70)
        
        # Generate 2 years of ML-informed forecasts
        forecast_df = self.generate_two_year_forecasts()
        
        if forecast_df is not None:
            # Validate the dataset
            self.validate_dataset(forecast_df)
            
            # Save complete dataset
            output_dir = self.save_complete_dataset(forecast_df)
            
            print("\n" + "="*70)
            print("SUCCESS: Complete 2-year ML-informed dataset generated!")
            print("="*70)
            print("\nGenerated files:")
            print("1. Generated forecasts CSV - Main forecast data with learned biases")
            print("2. Learned biases CSV - Error patterns from 90-day forecasts") 
            print("3. Actual weather CSV - Ground truth data")
            print("4. APSIM .met file - Format for crop modeling")
            print("5. Summary statistics - Performance metrics")
            print("6. Monthly analysis - Temporal patterns")
            print(f"\nAll files saved to: {output_dir}/")
            print("\nMethodology: Real forecast error patterns learned from 90-day")
            print("historical forecasts and applied to 2023-2024 data")
            
        else:
            print("ERROR: Failed to generate the dataset")

def main():
    """Main function"""
    try:
        generator = TwoYearForecastGenerator(LAT, LON)
        generator.main_workflow()
        
    except Exception as e:
        print(f"Unexpected error: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    main()