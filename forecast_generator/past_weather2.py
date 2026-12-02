# -*- coding: utf-8 -*-
"""
Two-Year Forecast Generator - 2023-2024 Aggressive Variant
Generates complete dataset for experimental use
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
        self.original_data = {}
        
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
                    'tmax': data['daily']['temperature_2m_max'],
                    'tmin': data['daily']['temperature_2m_min'],
                    'tavg': data['daily']['temperature_2m_mean'],
                    'rain': data['daily']['precipitation_sum'],
                    'radn': data['daily']['shortwave_radiation_sum'],
                    'wind': data['daily']['wind_speed_10m_max'],
                    'rh': data['daily']['relative_humidity_2m_mean']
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
                    'temperature': ['max', 'min', 'mean'],
                    'humidity': 'mean',
                    'precipitation': 'sum',
                    'wind_speed': 'mean',
                    'radiation': 'sum'
                }).reset_index()
                
                # Flatten column names and match requested format
                daily_forecasts.columns = ['date', 'tmax', 'tmin', 'tavg', 'rh', 'rain', 'wind', 'radn']
                
                # Convert radiation from W/m2 to MJ/m2/day
                daily_forecasts['radn'] = daily_forecasts['radn'] * 0.0864
                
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

    def get_realistic_radiation(self, month, day_of_year, rain_amount):
        """Calculate realistic solar radiation"""
        # Base radiation for Siaya (near equator)
        if rain_amount > 20:
            base_radn = 12 + np.random.normal(0, 2)  # Heavy rain
        elif rain_amount > 10:
            base_radn = 15 + np.random.normal(0, 2)  # Moderate rain
        elif rain_amount > 5:
            base_radn = 18 + np.random.normal(0, 2)  # Light rain
        elif rain_amount > 0:
            base_radn = 20 + np.random.normal(0, 2)  # Trace rain
        else:
            base_radn = 22 + np.random.normal(0, 2)  # No rain
        
        # Seasonal adjustment
        seasonal_adj = 2 * np.sin(2 * np.pi * (day_of_year - 172) / 365)
        realistic_radn = base_radn + seasonal_adj
        
        return max(8.0, min(28.0, realistic_radn))

    def generate_aggressive_rainfall(self, month, day_of_year, actual_rain):
        """Generate aggressive rainfall forecast (over-predicting)"""
        # Start with actual rainfall as base
        base_rain = actual_rain
        
        # Aggressive variant: over-predict rainfall
        # Add systematic over-prediction bias
        if actual_rain > 0:
            # For rainy days, over-predict by 30-50%
            overprediction_factor = np.random.uniform(1.3, 1.5)
            forecast_rain = base_rain * overprediction_factor
        else:
            # For dry days, 20% chance of false alarm with light rain
            false_alarm_prob = 0.20
            if np.random.random() < false_alarm_prob:
                forecast_rain = np.random.exponential(2.0)  # Light false rain
            else:
                forecast_rain = 0.0
        
        # Additional seasonal over-prediction
        if month in [3, 4, 5]:  # Long rains season
            forecast_rain *= 1.1
        elif month in [10, 11]:  # Short rains season
            forecast_rain *= 1.05
            
        return forecast_rain

    def generate_aggressive_forecast(self, actual_row, history):
        """Generate aggressive forecast variant"""
        date = actual_row['date']
        month = date.month
        day_of_year = date.timetuple().tm_yday
        
        # Use actual data as base
        actual_tavg = actual_row['tavg']
        actual_rain = actual_row['rain']
        actual_radn = actual_row['radn']
        actual_rh = actual_row['rh']
        
        # TEMPERATURE FORECAST - slight warm bias
        temp_error = np.random.normal(0.5, 1.2)  # Slight warm bias
        forecast_tavg = actual_tavg + temp_error
        forecast_tavg = max(16.0, min(32.0, forecast_tavg))
        
        # Min/max temperatures
        forecast_tmin = max(14.0, forecast_tavg - np.random.uniform(3, 6))
        forecast_tmax = min(35.0, forecast_tavg + np.random.uniform(4, 8))
        
        # AGGRESSIVE RAINFALL FORECAST
        forecast_rain = self.generate_aggressive_rainfall(month, day_of_year, actual_rain)
        
        # RADIATION FORECAST - adjusted for aggressive rainfall
        forecast_radn = self.get_realistic_radiation(month, day_of_year, forecast_rain)
        
        # HUMIDITY FORECAST - higher for aggressive rainfall
        if forecast_rain > 5:
            base_rh = 78 + np.random.normal(0, 8)  # Higher humidity
        elif forecast_rain > 0:
            base_rh = 73 + np.random.normal(0, 10)
        else:
            base_rh = 65 + np.random.normal(0, 12)
        
        forecast_rh = max(30, min(95, base_rh))
        
        # WIND SPEED
        forecast_wind = max(0.5, np.random.exponential(1.5))
        
        return {
            'tmax': round(forecast_tmax, 1),
            'tmin': round(forecast_tmin, 1),
            'rain': round(forecast_rain, 1),
            'radn': round(forecast_radn, 1),
            'rh': round(forecast_rh, 1),
            'wind': round(forecast_wind, 1)
        }

    def generate_two_year_forecasts(self):
        """Generate 2 years of aggressive forecasts (2023-2024)"""
        print("Generating 2-year aggressive forecasts (2023-2024)...")
        
        # Get actual data for both years
        start_date = datetime(2023, 1, 1)
        end_date = datetime(2024, 12, 31)
        actual_data = self.get_historical_actuals(start_date, end_date)
        
        if actual_data is None:
            print("Failed to get historical data for 2023-2024")
            return None
        
        # Generate forecasts
        generated_forecasts = []
        history = []
        
        for i, row in actual_data.iterrows():
            forecast = self.generate_aggressive_forecast(row, history)
            
            generated_forecasts.append({
                'date': row['date'].strftime('%Y-%m-%d'),
                'forecast_tmax': forecast['tmax'],
                'forecast_tmin': forecast['tmin'],
                'forecast_rain': forecast['rain'],
                'forecast_radn': forecast['radn'],
                'forecast_rh': forecast['rh'],
                'forecast_wind': forecast['wind'],
                'actual_tmax': row['tmax'],
                'actual_tmin': row['tmin'],
                'actual_rain': row['rain'],
                'actual_radn': row['radn'],
                'actual_rh': row['rh'],
                'actual_wind': row['wind'],
                'year': row['date'].year,
                'variant': 'aggressive',
                'source': 'generated_aggressive'
            })
            
            # Update history
            history.append({
                'date': row['date'],
                'tavg': row['tavg'],
                'rain': row['rain']
            })
            if len(history) > 14:
                history.pop(0)
            
            # Progress indicator
            if i % 100 == 0:
                print(f"Generated {i}/{len(actual_data)} forecasts...")
        
        forecast_df = pd.DataFrame(generated_forecasts)
        print(f"Completed generating {len(forecast_df)} days of aggressive forecasts")
        
        return forecast_df

    def save_complete_dataset(self, forecast_df, base_filename="siaya_aggressive_2023_2024"):
        """Save complete dataset including all required files"""
        print("Saving complete dataset...")
        
        output_dir = f"{base_filename}_complete"
        os.makedirs(output_dir, exist_ok=True)
        
        # 1. Save generated forecasts (main file) in requested format
        forecast_csv = f"{output_dir}/{base_filename}_generated_forecasts.csv"
        # Create simplified version with requested columns
        simplified_forecast = forecast_df[['date', 'forecast_tmax', 'forecast_tmin', 'forecast_rain', 
                                         'forecast_radn', 'forecast_rh', 'forecast_wind']].copy()
        simplified_forecast.columns = ['date', 'tmax', 'tmin', 'rain', 'radn', 'rh', 'wind']
        simplified_forecast.to_csv(forecast_csv, index=False)
        print(f"1. Saved generated forecasts: {forecast_csv}")
        
        # 2. Save 90-day historical forecast data in requested format
        forecast_90day = self.get_90day_forecast_data()
        if forecast_90day is not None:
            forecast_90day_csv = f"{output_dir}/{base_filename}_90day_historical_forecasts.csv"
            # Select and rename columns to match requested format
            forecast_90day_simple = forecast_90day[['date', 'tmax', 'tmin', 'rain', 'radn', 'rh', 'wind']].copy()
            forecast_90day_simple.to_csv(forecast_90day_csv, index=False)
            print(f"2. Saved 90-day historical forecasts: {forecast_90day_csv}")
        
        # 3. Save actual weather data in requested format
        actual_csv = f"{output_dir}/{base_filename}_actual_weather.csv"
        actual_data_simple = forecast_df[['date', 'actual_tmax', 'actual_tmin', 'actual_rain', 
                                        'actual_radn', 'actual_rh', 'actual_wind']].copy()
        actual_data_simple.columns = ['date', 'tmax', 'tmin', 'rain', 'radn', 'rh', 'wind']
        actual_data_simple.to_csv(actual_csv, index=False)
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
                es = 6.112 * np.exp((17.67 * ((row['forecast_tmax'] + row['forecast_tmin'])/2)) / ((row['forecast_tmax'] + row['forecast_tmin'])/2 + 243.5))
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
                'forecast_avg_tmax': year_data['forecast_tmax'].mean(),
                'forecast_avg_tmin': year_data['forecast_tmin'].mean(),
                'actual_rain_days': len(year_data[year_data['actual_rain'] > 0.1]),
                'actual_total_rain': year_data['actual_rain'].sum(),
                'actual_avg_radn': year_data['actual_radn'].mean(),
                'actual_avg_tmax': year_data['actual_tmax'].mean(),
                'actual_avg_tmin': year_data['actual_tmin'].mean(),
                'rain_bias': year_data['forecast_rain'].sum() - year_data['actual_rain'].sum(),
                'tmax_bias': year_data['forecast_tmax'].mean() - year_data['actual_tmax'].mean(),
                'tmin_bias': year_data['forecast_tmin'].mean() - year_data['actual_tmin'].mean()
            }
            stats_data.append(stats)
        
        # Overall statistics
        overall_stats = {
            'year': '2023-2024',
            'total_days': len(forecast_df),
            'forecast_rain_days': len(forecast_df[forecast_df['forecast_rain'] > 0.1]),
            'forecast_total_rain': forecast_df['forecast_rain'].sum(),
            'forecast_avg_radn': forecast_df['forecast_radn'].mean(),
            'forecast_avg_tmax': forecast_df['forecast_tmax'].mean(),
            'forecast_avg_tmin': forecast_df['forecast_tmin'].mean(),
            'actual_rain_days': len(forecast_df[forecast_df['actual_rain'] > 0.1]),
            'actual_total_rain': forecast_df['actual_rain'].sum(),
            'actual_avg_radn': forecast_df['actual_radn'].mean(),
            'actual_avg_tmax': forecast_df['actual_tmax'].mean(),
            'actual_avg_tmin': forecast_df['actual_tmin'].mean(),
            'rain_bias': forecast_df['forecast_rain'].sum() - forecast_df['actual_rain'].sum(),
            'tmax_bias': forecast_df['forecast_tmax'].mean() - forecast_df['actual_tmax'].mean(),
            'tmin_bias': forecast_df['forecast_tmin'].mean() - forecast_df['actual_tmin'].mean()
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
            'forecast_tmax': 'mean',
            'actual_tmax': 'mean',
            'forecast_tmin': 'mean',
            'actual_tmin': 'mean',
            'forecast_radn': 'mean',
            'actual_radn': 'mean'
        }).round(2)
        
        monthly_stats.columns = ['forecast_rain_sum', 'days', 'forecast_rain_days',
                               'actual_rain_sum', 'actual_days', 'actual_rain_days',
                               'forecast_tmax_avg', 'actual_tmax_avg',
                               'forecast_tmin_avg', 'actual_tmin_avg',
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
        print(f"Bias (over-prediction): {rain_bias:.1f} mm ({rain_bias/actual_rain_total*100:.1f}%)")
        
        # Radiation validation
        avg_forecast_radn = forecast_df['forecast_radn'].mean()
        avg_actual_radn = forecast_df['actual_radn'].mean()
        
        print(f"\nRadiation Summary:")
        print(f"Forecast average: {avg_forecast_radn:.1f} MJ/m2")
        print(f"Actual average: {avg_actual_radn:.1f} MJ/m2")
        
        # Temperature validation
        avg_forecast_tmax = forecast_df['forecast_tmax'].mean()
        avg_actual_tmax = forecast_df['actual_tmax'].mean()
        avg_forecast_tmin = forecast_df['forecast_tmin'].mean()
        avg_actual_tmin = forecast_df['actual_tmin'].mean()
        
        print(f"\nTemperature Summary:")
        print(f"Forecast Tmax average: {avg_forecast_tmax:.1f} C")
        print(f"Actual Tmax average: {avg_actual_tmax:.1f} C")
        print(f"Forecast Tmin average: {avg_forecast_tmin:.1f} C")
        print(f"Actual Tmin average: {avg_actual_tmin:.1f} C")
        print(f"Tmax bias: {avg_forecast_tmax - avg_actual_tmax:.2f} C")
        print(f"Tmin bias: {avg_forecast_tmin - avg_actual_tmin:.2f} C")

    def main_workflow(self):
        """Main workflow for generating 2-year dataset"""
        print("TWO-YEAR AGGRESSIVE FORECAST GENERATOR")
        print("Generating complete dataset for 2023-2024")
        print("="*60)
        
        # Generate 2 years of aggressive forecasts
        forecast_df = self.generate_two_year_forecasts()
        
        if forecast_df is not None:
            # Validate the dataset
            self.validate_dataset(forecast_df)
            
            # Save complete dataset
            output_dir = self.save_complete_dataset(forecast_df)
            
            print("\n" + "="*60)
            print("SUCCESS: Complete 2-year dataset generated!")
            print("="*60)
            print("\nGenerated files:")
            print("1. siaya_aggressive_2023_2024_generated_forecasts.csv - Main forecast data")
            print("2. siaya_aggressive_2023_2024_90day_historical_forecasts.csv - 90-day forecast patterns")
            print("3. siaya_aggressive_2023_2024_actual_weather.csv - Actual weather data")
            print("4. siaya_aggressive_2023_2024.met - APSIM format for 2023-2024")
            print("5. siaya_aggressive_2023_2024_summary_STATS.csv - Summary statistics")
            print("6. siaya_aggressive_2023_2024_monthly_ANALYSIS.csv - Monthly analysis")
            print(f"\nAll files saved to: {output_dir}/")
            print("\nThis dataset is ready for your experiments!")
            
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