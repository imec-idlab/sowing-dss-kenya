# -*- coding: utf-8 -*-
"""
Historical Forecast Data Generator - FIXED REALISTIC VERSION
Completely revised statistical generation for realistic weather patterns
"""

import requests
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import warnings
warnings.filterwarnings('ignore')

# Configuration
LAT, LON = 0.0188, 34.3238
SITE_NAME = "SIAYA"

class ForecastGenerator:
    def __init__(self, lat, lon):
        self.lat = lat
        self.lon = lon
        self.original_data = {}
        
    def get_historical_actuals(self, start_date, end_date):
        """Get actual historical weather data"""
        print("Downloading historical actual weather data...")
        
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
            response = requests.get(url, params=params, timeout=15)
            print("Historical API response status: " + str(response.status_code))
            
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
                print("Downloaded " + str(len(df_clean)) + " days of historical actual data")
                return df_clean
                
        except Exception as e:
            print("Error downloading historical data: " + str(e))
            return None

    def get_realistic_radiation(self, month, day_of_year, rain_amount, cloud_cover=0.5):
        """Calculate realistic solar radiation based on location and season"""
        # Siaya is near equator, so radiation is relatively constant year-round
        # but varies with cloud cover/rainfall
        
        # Clear sky radiation at equator (MJ/m²/day)
        if 1 <= month <= 12:  # Near equator - relatively constant
            clear_sky = 22.0 + 3.0 * np.sin(2 * np.pi * (day_of_year - 80) / 365)
        else:
            clear_sky = 22.0
        
        # Reduce radiation based on rainfall
        if rain_amount > 20:
            reduction = 0.7  # Heavy rain - 70% reduction
        elif rain_amount > 10:
            reduction = 0.6  # Moderate rain - 60% reduction
        elif rain_amount > 5:
            reduction = 0.5  # Light rain - 50% reduction
        elif rain_amount > 0:
            reduction = 0.3  # Trace rain - 30% reduction
        else:
            reduction = 0.1  # No rain - 10% reduction for typical clouds
        
        realistic_radn = clear_sky * (1 - reduction)
        
        # Add some random variation
        realistic_radn += np.random.normal(0, 1.5)
        
        # Ensure realistic bounds for Siaya
        return max(8.0, min(28.0, realistic_radn))

    def get_realistic_rainfall(self, month, day_of_year, recent_rain_history):
        """Generate realistic rainfall for Siaya's climate"""
        # Siaya rainfall patterns (based on actual climate data)
        day_of_year = day_of_year
        
        # Long rains: March-May
        if 60 <= day_of_year <= 150:
            if 75 <= day_of_year <= 105:  # Peak long rains
                rain_prob = 0.45
                mean_amount = 8.0
            else:
                rain_prob = 0.35
                mean_amount = 6.0
                
        # Short rains: October-November
        elif 275 <= day_of_year <= 330:
            if 285 <= day_of_year <= 315:  # Peak short rains
                rain_prob = 0.40
                mean_amount = 6.0
            else:
                rain_prob = 0.30
                mean_amount = 4.0
                
        # Dry seasons
        else:
            if 151 <= day_of_year <= 180:  # June
                rain_prob = 0.15
                mean_amount = 2.0
            elif 181 <= day_of_year <= 240:  July-August
                rain_prob = 0.08
                mean_amount = 1.0
            elif 241 <= day_of_year <= 274:  # September
                rain_prob = 0.20
                mean_amount = 3.0
            else:  # December-February
                rain_prob = 0.12
                mean_amount = 1.5
        
        # Adjust probability based on recent rainfall (persistence)
        if len(recent_rain_history) > 0:
            recent_rain_avg = np.mean([r for r in recent_rain_history[-3:] if r > 0])
            if recent_rain_avg > 5:
                rain_prob *= 1.2  # Increase probability if recently wet
            elif recent_rain_avg == 0:
                rain_prob *= 0.8  # Decrease probability if recently dry
        
        # Generate rainfall
        if np.random.random() < rain_prob:
            # Use gamma distribution for more realistic rainfall amounts
            rainfall = np.random.gamma(shape=2.0, scale=mean_amount/2.0)
            # Cap extreme events
            rainfall = min(rainfall, mean_amount * 4)
        else:
            rainfall = 0.0
        
        return max(0.0, rainfall)

    def generate_realistic_forecast(self, actual_row, history, variant="realistic"):
        """Generate realistic forecast based on actual patterns"""
        date = actual_row['date']
        month = date.month
        day_of_year = date.timetuple().tm_yday
        
        # Use actual data as base but add realistic forecast error
        actual_tavg = actual_row['tavg_actual']
        actual_rain = actual_row['rain_actual']
        actual_radn = actual_row['radn_actual']
        actual_rh = actual_row['rh_actual']
        
        # Get recent rainfall for persistence
        recent_rain = []
        if len(history) > 0:
            recent_rain = [h['rain_actual'] for h in history[-7:]]  # Last 7 days
        
        # TEMPERATURE FORECAST - realistic errors
        # Forecast error: ±2°C for temperature
        temp_error = np.random.normal(0, 1.2)
        forecast_tavg = actual_tavg + temp_error
        
        # Ensure realistic temperature ranges for Siaya
        forecast_tavg = max(16.0, min(32.0, forecast_tavg))
        
        # Min/max temperatures with realistic relationships
        forecast_tmin = max(14.0, forecast_tavg - np.random.uniform(3, 6))
        forecast_tmax = min(35.0, forecast_tavg + np.random.uniform(4, 8))
        
        # RAINFALL FORECAST - realistic based on climate
        forecast_rain = self.get_realistic_rainfall(month, day_of_year, recent_rain)
        
        # RADIATION FORECAST - realistic based on rainfall and season
        forecast_radn = self.get_realistic_radiation(month, day_of_year, forecast_rain)
        
        # HUMIDITY FORECAST - realistic relationships
        if forecast_rain > 5:
            # Higher humidity on rainy days
            base_rh = 75 + np.random.normal(0, 8)
        elif forecast_rain > 0:
            base_rh = 70 + np.random.normal(0, 10)
        else:
            base_rh = 60 + np.random.normal(0, 12)
        
        forecast_rh = max(30, min(95, base_rh))
        
        # WIND SPEED - realistic for Siaya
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

    def generate_all_forecast_variants(self, start_date, end_date):
        """Generate realistic forecast variants"""
        print("Generating realistic forecast variants...")
        
        # Get actual historical data
        actual_data = self.get_historical_actuals(start_date, end_date)
        if actual_data is None:
            print("Failed to get historical data")
            return None
        
        variants = ["realistic", "conservative", "aggressive"]
        all_variants_data = {}
        
        for variant in variants:
            print(f"\nGenerating {variant} forecast variant...")
            generated_forecasts = []
            history = []
            
            for i, row in actual_data.iterrows():
                forecast = self.generate_realistic_forecast(row, history, variant)
                
                # Apply variant-specific adjustments
                if variant == "conservative":
                    # Conservative: lower rainfall estimates
                    forecast['forecast_rain'] = round(forecast['forecast_rain'] * 0.7, 1)
                elif variant == "aggressive":
                    # Aggressive: higher rainfall estimates
                    forecast['forecast_rain'] = round(forecast['forecast_rain'] * 1.3, 1)
                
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
                    'variant': variant,
                    'source': 'improved_statistical'
                })
                
                # Update history
                history.append({
                    'date': row['date'],
                    'tavg_actual': row['tavg_actual'],
                    'rain_actual': row['rain_actual']
                })
                if len(history) > 14:
                    history.pop(0)
            
            variant_df = pd.DataFrame(generated_forecasts)
            all_variants_data[variant] = variant_df
            
            # Print validation statistics
            self.validate_forecast_variant(variant_df, variant)
        
        self.all_forecast_variants = all_variants_data
        return all_variants_data

    def validate_forecast_variant(self, variant_df, variant_name):
        """Validate forecast quality and print statistics"""
        print(f"\n--- {variant_name.upper()} VARIANT VALIDATION ---")
        
        # Basic statistics
        total_days = len(variant_df)
        rain_days = len(variant_df[variant_df['forecast_rain'] > 0.1])
        total_rain = variant_df['forecast_rain'].sum()
        avg_radn = variant_df['forecast_radn'].mean()
        
        print(f"Total days: {total_days}")
        print(f"Rain days: {rain_days} ({rain_days/total_days*100:.1f}%)")
        print(f"Total rainfall: {total_rain:.1f}mm")
        print(f"Average radiation: {avg_radn:.1f} MJ/m²")
        
        # Compare with actuals
        if 'actual_rain' in variant_df.columns:
            actual_rain_days = len(variant_df[variant_df['actual_rain'] > 0.1])
            actual_total_rain = variant_df['actual_rain'].sum()
            actual_avg_radn = variant_df['actual_radn'].mean()
            
            print(f"Actual rain days: {actual_rain_days} ({actual_rain_days/total_days*100:.1f}%)")
            print(f"Actual total rainfall: {actual_total_rain:.1f}mm")
            print(f"Actual average radiation: {actual_avg_radn:.1f} MJ/m²")
            
            # Error statistics
            temp_mae = (variant_df['forecast_tavg'] - variant_df['actual_tavg']).abs().mean()
            rain_mae = (variant_df['forecast_rain'] - variant_df['actual_rain']).abs().mean()
            
            print(f"Temperature MAE: {temp_mae:.2f}°C")
            print(f"Rainfall MAE: {rain_mae:.2f}mm")

    def save_all_variants_data(self, base_filename="siaya_2023_realistic"):
        """Save all forecast variants"""
        print("\nSaving all forecast variants...")
        
        import os
        output_dir = f"{base_filename}_output"
        os.makedirs(output_dir, exist_ok=True)
        
        # Save individual variants
        for variant, df in self.all_forecast_variants.items():
            variant_csv = f"{output_dir}/{base_filename}_{variant}.csv"
            df.to_csv(variant_csv, index=False)
            print(f"Saved {variant} forecasts to: {variant_csv}")
            
            # Save APSIM .met file
            self.create_apsim_met_file(df, f"{output_dir}/{base_filename}_{variant}")
        
        # Save combined file
        combined_data = []
        for variant, df in self.all_forecast_variants.items():
            combined_data.append(df)
        
        combined_df = pd.concat(combined_data, ignore_index=True)
        combined_csv = f"{output_dir}/{base_filename}_COMBINED.csv"
        combined_df.to_csv(combined_csv, index=False)
        print(f"Saved combined forecasts to: {combined_csv}")
        
        # Save comparison statistics
        self.save_comparison_stats(combined_df, f"{output_dir}/{base_filename}_COMPARISON")
        
        print(f"\nAll files saved to: {output_dir}/")

    def save_comparison_stats(self, combined_df, filename):
        """Save comparison statistics"""
        variants = combined_df['variant'].unique()
        
        stats_data = []
        for variant in variants:
            variant_data = combined_df[combined_df['variant'] == variant]
            
            stats = {
                'variant': variant,
                'total_days': len(variant_data),
                'rain_days': len(variant_data[variant_data['forecast_rain'] > 0.1]),
                'rain_days_percent': (len(variant_data[variant_data['forecast_rain'] > 0.1]) / len(variant_data)) * 100,
                'total_rainfall': variant_data['forecast_rain'].sum(),
                'avg_radiation': variant_data['forecast_radn'].mean(),
                'avg_temperature': variant_data['forecast_tavg'].mean()
            }
            
            if 'actual_rain' in variant_data.columns:
                stats.update({
                    'actual_rain_days': len(variant_data[variant_data['actual_rain'] > 0.1]),
                    'actual_total_rainfall': variant_data['actual_rain'].sum(),
                    'temperature_mae': (variant_data['forecast_tavg'] - variant_data['actual_tavg']).abs().mean(),
                    'rainfall_mae': (variant_data['forecast_rain'] - variant_data['actual_rain']).abs().mean()
                })
            
            stats_data.append(stats)
        
        stats_df = pd.DataFrame(stats_data)
        stats_csv = f"{filename}_STATS.csv"
        stats_df.to_csv(stats_csv, index=False)
        print(f"Saved comparison statistics to: {stats_csv}")

    def create_apsim_met_file(self, forecast_df, filename):
        """Create APSIM .met format file"""
        variant = forecast_df['variant'].iloc[0] if 'variant' in forecast_df.columns else 'unknown'
        
        with open(f"{filename}.met", 'w') as f:
            # Write header
            f.write("[weather.met.weather]\n\n")
            f.write(f"StationName = {SITE_NAME}_{variant.upper()}_Forecasts\n")
            f.write("latitude = " + str(self.lat) + "\n")
            f.write("longitude = " + str(self.lon) + "\n")
            f.write("tav = 24.0\n")
            f.write("amp = 3.5\n\n")
            
            # Write column headers
            f.write("! Date   radn   maxt   mint   rain    pan    vp     code\n")
            f.write("! ( )   (MJ/m2) (oC)   (oC)   (mm)   (mm)   (hPa)   ( )\n")
            f.write("! ------------------------------------------------------\n")
            
            # Write data
            for _, row in forecast_df.iterrows():
                es = 6.112 * np.exp((17.67 * row['forecast_tavg']) / (row['forecast_tavg'] + 243.5))
                vp = (row['forecast_rh'] / 100) * es
                
                f.write(row['date'] + " " + 
                       str(round(row['forecast_radn'], 1)) + " " + 
                       str(round(row['forecast_tmax'], 1)) + " " +
                       str(round(row['forecast_tmin'], 1)) + " " + 
                       str(round(row['forecast_rain'], 1)) + " " + 
                       str(0.0) + " " + str(round(vp, 1)) + " " + str(0) + "\n")
        
        print(f"Created APSIM .met file: {filename}.met")

    def main_workflow(self):
        """Main workflow"""
        print("Starting REALISTIC forecast generation...")
        
        # Generate forecasts for 2023
        historical_start = datetime(2023, 1, 1)
        historical_end = datetime(2023, 12, 31)
        
        all_variants = self.generate_all_forecast_variants(historical_start, historical_end)
        
        if all_variants:
            # Save all data
            base_name = "siaya_2023_improved"
            self.save_all_variants_data(base_name)
            
            print("\n" + "="*60)
            print("SUCCESS: Realistic forecasts generated and saved!")
            print("="*60)
            print("\nKey improvements in this version:")
            print("? Realistic radiation values (15-25 MJ/m² typical)")
            print("? Accurate rainfall patterns for Siaya climate")
            print("? Proper temperature relationships")
            print("? Realistic forecast errors")
            print(f"\nFiles saved to: siaya_2023_improved_output/")
            
        else:
            print("ERROR: Failed to generate forecasts")

def main():
    """Main function"""
    print("Historical Forecast Generator - REALISTIC FIXED VERSION")
    print("Completely revised for realistic weather patterns")
    print("=" * 60)
    
    try:
        generator = ForecastGenerator(LAT, LON)
        generator.main_workflow()
        
    except Exception as e:
        print(f"Unexpected error: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    main()