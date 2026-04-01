# -*- coding: utf-8 -*-
import os
import json
import itertools

BASE_FILE = "base_files15/sorghum_base.apsimx"
OUTPUT_DIR = "scenarios15"
os.makedirs(OUTPUT_DIR, exist_ok=True)

# Sorghum-specific parameters
cultivars = ["early"]  # Changed to sorghum cultivar
fertiliser_rates = [80]   
fertiliser_types = ["DAP"] 
row_spacings = [750]      
populations = [8]         # Increased population for sorghum (plants/m2)

rainfall_patterns = [
    # Light rainfall patterns
    (1, 5), (1, 6), (1, 7),     # 1mm for 5,6,7 consecutive days
    (3, 4), (3, 5), (3, 6),     # 3mm for 4,5,6 consecutive days
    (5, 3), (5, 4), (5, 5),     # 5mm for 3,4,5 consecutive days
    
    # Medium rainfall patterns  
    (7, 3), (7, 4), (7, 5),     # 7mm for 3,4,5 consecutive days
    (10, 2), (10, 3), (10, 4),  # 10mm for 2,3,4 consecutive days
    (12, 2), (12, 3), (12, 4),  # 12mm for 2,3,4 consecutive days
    
    # Heavy rainfall patterns
    (15, 2), (15, 3), (15, 4),  # 15mm for 2,3,4 consecutive days
    (18, 2), (18, 3),           # 18mm for 2,3 consecutive days
    (20, 2), (20, 3),           # 20mm for 2,3 consecutive days
    (22, 1), (22, 2)            # 22mm for 1,2 consecutive days
]

soil_water_volumetric = [0.30]    
soil_temperatures = [23]          
atmospheric_temperatures = [20]   

def find_simulation_node(root_json):
    """Find the actual Simulation node (not Simulations)"""
    if root_json.get("$type", "").startswith("Models.Core.Simulation,"):
        return root_json
    if root_json.get("$type", "").startswith("Models.Core.Simulations,"):
        for child in root_json.get("Children", []):
            if child.get("$type", "").startswith("Models.Core.Simulation,"):
                return child
    def find_sim_recursive(obj):
        if isinstance(obj, dict):
            if obj.get("$type", "").startswith("Models.Core.Simulation,"):
                return obj
            for value in obj.values():
                result = find_sim_recursive(value)
                if result:
                    return result
        elif isinstance(obj, list):
            for item in obj:
                result = find_sim_recursive(item)
                if result:
                    return result
        return None
    return find_sim_recursive(root_json)

def find_field_zone(sim):
    """Find the Field zone in the simulation"""
    for child in sim.get("Children", []):
        if child.get("$type") == "Models.Core.Zone, Models" and child.get("Name") == "Field":
            return child
    raise RuntimeError("No Field zone found in simulation")

def create_auto_sow_manager(sim, cultivar, population, row_spacing, rain_amount, consecutive_days):
    """FIXED sowing manager with PROPER C# code generation for SORGHUM"""
    # Calculate values for C# code
    display_days = min(consecutive_days, 5)
    buffer_size = consecutive_days + 5
    
    mgr = {
        "$type": "Models.Manager, Models",
        "Name": "SowManager",
        "CodeArray": [
            "using System;",
            "using System.Collections.Generic;",
            "using Models.Core;",
            "using Models.PMF;",
            "",
            "namespace Models",
            "{",
            "    [Serializable]",
            "    public class Script : Model",
            "    {",
            "        [Link] private Plant Sorghum;",  # Changed to Sorghum
            "        [Link] private Clock Clock;",
            "        [Link] private Models.Climate.Weather Weather;",
            "        ",
            "        private List<double> recentRainfall = new List<double>();",
            "        private DateTime lastRainUpdate = DateTime.MinValue;",
            "        private int lastSownYear = 0;",
            "        private string lastSownSeason = \"\";",
            f"        private double requiredRainAmount = {rain_amount}.0;",
            f"        private int requiredConsecutiveDays = {consecutive_days};",
            "        ",
            "        [EventSubscribe(\"DoManagement\")]",
            "        private void OnDoManagement(object s, EventArgs e)",
            "        {",
            "            if (Sorghum.IsAlive) return;",  # Changed to Sorghum
            "            ",
            "            // Update rainfall tracking",
            "            UpdateRainfallTracking();",
            "            ",
            "            // Sorghum planting seasons in Kenya: Long rains (Mar-May), Short rains (Sep-Nov)",
            "            bool inLongRains = (Clock.Today.Month >= 3 && Clock.Today.Month <= 5);",
            "            bool inShortRains = (Clock.Today.Month >= 9 && Clock.Today.Month <= 11);",
            "            bool inPlantingSeason = inLongRains || inShortRains;",
            "            ",
            "            // Determine current season",
            "            string currentSeason = inLongRains ? \"LongRains\" : \"ShortRains\";",
            "            ",
            "            // Only try sowing once per season per year",
            "            bool alreadySownThisSeason = (lastSownYear == Clock.Today.Year && lastSownSeason == currentSeason);",
            "            ",
            "            if (inPlantingSeason && !alreadySownThisSeason)",
            "            {",
            f"                // Check for {consecutive_days} CONSECUTIVE days with >= {rain_amount}mm rain",
            "                if (HasConsecutiveRainyDays())",
            "                {",
            "                    SowNow(currentSeason + \"_ConsecutiveRain\");",
            "                    return;",
            "                }",
            "            }",
            "            ",
            "            // FALLBACK DISABLED - Commented out to only depend on triggers",
            "            // If no suitable rain pattern by end of season, DO NOT sow on last possible day",
            "            /*",
            "            if (!alreadySownThisSeason && inPlantingSeason)",
            "            {",
            "                // Sow on last day of May or November if no suitable conditions found",
            "                if ((Clock.Today.Month == 5 && Clock.Today.Day == 31) || ",
            "                    (Clock.Today.Month == 11 && Clock.Today.Day == 30))",
            "                {",
            "                    SowNow(currentSeason + \"_Fallback\");",
            "                }",
            "            }",
            "            */",
            "            ",
            "            // Reset tracking at start of each year to allow new sowings",
            "            if (Clock.Today.Month == 1 && Clock.Today.Day == 1)",
            "            {",
            "                lastSownYear = 0;",
            "                lastSownSeason = \"\";",
            "                recentRainfall.Clear();",
            "            }",
            "        }",
            "        ",
            "        private void UpdateRainfallTracking()",
            "        {",
            "            // Only add new rainfall data once per day",
            "            if (Clock.Today != lastRainUpdate)",
            "            {",
            "                // Insert at position 0 - most recent day is ALWAYS at index 0",
            "                recentRainfall.Insert(0, Weather.Rain);",
            f"                // Keep enough days to check for consecutive patterns",
            f"                if (recentRainfall.Count > {buffer_size})",
            "                    recentRainfall.RemoveAt(recentRainfall.Count - 1);",
            "                ",
            "                // Debug: print recent rainfall",
            "                System.Console.WriteLine(\"Rainfall tracking updated: \" + Clock.Today + \" - \" + Weather.Rain + \"mm\");",
            f"                if (recentRainfall.Count >= {min(consecutive_days, 3)})",
            "                {",
            "                    System.Console.Write(\"Recent rainfall (most recent first): \");",
            f"                    for (int i = 0; i < {display_days} && i < recentRainfall.Count; i++)",
            "                    {",
            "                        System.Console.Write(recentRainfall[i] + \"mm\");",
            f"                        if (i < {display_days - 1} && i < recentRainfall.Count - 1)",
            "                            System.Console.Write(\", \");",
            "                    }",
            "                    System.Console.WriteLine();",
            "                }",
            "                ",
            "                lastRainUpdate = Clock.Today;",
            "            }",
            "        }",
            "        ",
            "        private bool HasConsecutiveRainyDays()",
            "        {",
            f"            // Need at least {consecutive_days} days of data",
            f"            if (recentRainfall.Count < {consecutive_days}) return false;",
            "            ",
            f"            // Check ONLY the most recent {consecutive_days} days",
            f"            // Index 0 = today, Index 1 = yesterday, Index 2 = day before yesterday, etc.",
            f"            for (int i = 0; i < {consecutive_days}; i++)",
            "            {",
            "                double dayRain = recentRainfall[i];",
            "                if (dayRain < requiredRainAmount)",
            "                {",
            f"                    System.Console.WriteLine(\"FAIL: Day \" + (i+1) + \" ago had \" + dayRain + \"mm (need {rain_amount}mm)\");",
            "                    return false;",
            "                }",
            "            }",
            "            ",
            "            // All recent consecutive days met the requirement",
            f"            System.Console.WriteLine(\"SUCCESS: Last {consecutive_days} days all had >= {rain_amount}mm rain\");",
            "            return true;",
            "        }",
            "        ",
            "        private void SowNow(string season)",
            "        {",
            "            try",
            "            {",
            f"                Sorghum.Sow(population: {population}.0,",  # Changed to Sorghum
            f"                               cultivar: \"{cultivar}\",",
            "                               depth: 50.0,",
            f"                               rowSpacing: {row_spacing}.0);",
            "                lastSownYear = Clock.Today.Year;",
            "                lastSownSeason = season;",
            f"               System.Console.WriteLine(\"SOWING TRIGGERED: \" + Clock.Today + \" - {consecutive_days} consecutive days with >= {rain_amount}mm rain\");",
            "            }",
            "            catch (Exception ex)",
            "            {",
            "                // If sowing fails, allow retry",
            f"               System.Console.WriteLine(\"SOWING FAILED: \" + ex.Message);",
            "            }",
            "        }",
            "    }",
            "}"
        ],
        "Children": []
    }
    
    sim["Children"] = [c for c in sim["Children"] if c.get("Name") not in ["SowManager", "Sow on a fixed date"]]
    sim["Children"].append(mgr)

def create_fertiliser_manager(field_zone, fertiliser_type, fertiliser_rate):
    """Fertilizer manager updated for sorghum"""
    if fertiliser_rate == 0:
        return
    
    fert_code = [
        "using System;",
        "using Models.Core;",
        "using Models.PMF;",
        "",
        "namespace Models",
        "{",
        "    [Serializable]",
        "    public class Script : Model",
        "    {",
        "        [Link] private Plant Sorghum;",  # Changed to Sorghum
        "        [Link] private Clock Clock;",
        "        [Link] private Fertiliser FertiliserModule;",
        "",
        "        private bool fertiliserApplied = false;",
        "",
        "        [EventSubscribe(\"DoManagement\")]",
        "        private void OnDoManagement(object s, EventArgs e)",
        "        {",
        "            if (Sorghum.IsAlive && !fertiliserApplied && Sorghum.Phenology.Stage >= 3)",  # Changed to Sorghum
        "            {",
        f"                FertiliserModule.Apply({fertiliser_rate}.0, \"{fertiliser_type}\");",
        "                fertiliserApplied = true;",
        "            }",
        "",
        "            if (!Sorghum.IsAlive)",  # Changed to Sorghum
        "            {",
        "                fertiliserApplied = false;",
        "            }",
        "        }",
        "    }",
        "}"
    ]
    
    fert_mgr = {
        "$type": "Models.Manager, Models",
        "Name": "FertiliserManager",
        "CodeArray": fert_code,
        "Children": []
    }
    
    field_zone["Children"] = [c for c in field_zone.get("Children", []) if c.get("Name") != "FertiliserManager"]
    field_zone["Children"].append(fert_mgr)

def update_report_to_daily(field_zone):
    """Update report to daily"""
    for child in field_zone.get("Children", []):
        if (child.get("$type") == "Models.Report, Models" and 
            child.get("Name") == "Report"):
            child["EventNames"] = ["[Clock].DoReport"]
            break

def modify_initial_conditions(field_zone, soil_water):
    """Modify initial soil conditions"""
    for child in field_zone.get("Children", []):
        if child.get("$type") == "Models.Soils.Soil, Models":
            for soil_child in child.get("Children", []):
                if soil_child.get("Name") == "Water":
                    num_layers = len(soil_child.get("Thickness", []))
                    soil_child["InitialValues"] = [soil_water] * num_layers
                    break
            break

def remove_problematic_managers(field_zone):
    """Remove problematic managers"""
    field_zone["Children"] = [c for c in field_zone.get("Children", []) 
                            if c.get("Name") not in ["Management"]]

# Load base file
try:
    with open(BASE_FILE, 'r', encoding='utf-8') as f:
        base_data = json.load(f)
except Exception as e:
    print(f"Error loading base file: {e}")
    exit(1)

base_sim = find_simulation_node(base_data)
if not base_sim:
    print("No Simulation found in base file!")
    exit(1)

print("GENERATING SORGHUM SCENARIOS WITH EXPANDED RAINFALL PATTERNS")
print("=" * 60)

# Calculate total scenarios
total_combinations = (
    len(cultivars) * 
    len(fertiliser_rates) * 
    len(fertiliser_types) * 
    len(populations) * 
    len(row_spacings) * 
    len(rainfall_patterns) * 
    len(soil_water_volumetric) * 
    len(soil_temperatures) * 
    len(atmospheric_temperatures)
)

print(f"Total scenarios to generate: {total_combinations}")
print(f"Sorghum cultivar: {cultivars[0]}")
print(f"Population: {populations[0]} plants/m2")
print("\nTesting EXPANDED consecutive rainfall patterns:")
print("1mm rainfall: 5, 6, 7 consecutive days")
print("3mm rainfall: 4, 5, 6 consecutive days")
print("5mm rainfall: 3, 4, 5 consecutive days")
print("7mm rainfall: 3, 4, 5 consecutive days")
print("10mm rainfall: 2, 3, 4 consecutive days")
print("12mm rainfall: 2, 3, 4 consecutive days")
print("15mm rainfall: 2, 3, 4 consecutive days")
print("18mm rainfall: 2, 3 consecutive days")
print("20mm rainfall: 2, 3 consecutive days")
print("22mm rainfall: 1, 2 consecutive days")
print(f"\nTotal patterns: {len(rainfall_patterns)}")
print("\nFALLBACK SOWING DISABLED - Only triggers on consecutive rain patterns!")
print("Some scenarios may not sow if rainfall patterns aren't met!")

scenario_id = 1
total_scenarios = total_combinations

# Create a mapping of scenario numbers to rain patterns for analysis
rain_pattern_mapping = {}
for i, (rain_amount, consecutive_days) in enumerate(rainfall_patterns, 1):
    rain_pattern_mapping[i] = f"{rain_amount}mm_{consecutive_days}days"

print(f"\nRain pattern mapping:")
for i in range(1, len(rainfall_patterns) + 1):
    print(f"  Scenario {i:2d}: {rain_pattern_mapping[i]}")

for (cultivar, fert_rate, fert_type, pop, spacing, 
     (rain_amount, consecutive_days), soil_water, soil_temp, atmos_temp) in itertools.product(
        cultivars, 
        fertiliser_rates,
        fertiliser_types, 
        populations,
        row_spacings,
        rainfall_patterns,
        soil_water_volumetric,
        soil_temperatures,
        atmospheric_temperatures
    ):
    
    try:
        # Create deep copy of the SIMULATION only
        sim_copy = json.loads(json.dumps(base_sim))
        sim_copy["Name"] = f"Sim_{rain_amount}mm_{consecutive_days}days"
        
        # Find the Field zone in the copy
        field_zone = find_field_zone(sim_copy)
        
        # Apply modifications
        create_auto_sow_manager(sim_copy, cultivar, pop, spacing, rain_amount, consecutive_days)
        remove_problematic_managers(field_zone)
        create_fertiliser_manager(field_zone, fert_type, fert_rate)
        modify_initial_conditions(field_zone, soil_water)
        update_report_to_daily(field_zone)
        
        # Create proper APSIM file structure
        scenario = {
            "$type": "Models.Core.Simulations, Models",
            "Version": base_data.get("Version", 195),
            "Name": "Simulations",
            "Children": [
                sim_copy,
                {
                    "$type": "Models.Storage.DataStore, Models",
                    "Name": "DataStore"
                }
            ]
        }
        
        out_path = os.path.join(OUTPUT_DIR, f"sorghum_rain_trigger_{scenario_id:03d}.apsimx")
        with open(out_path, "w") as f:
            json.dump(scenario, f, indent=2)
        
        print(f"Generated scenario {scenario_id}/{total_scenarios}: {rain_amount}mm for {consecutive_days} consecutive days")
        
        scenario_id += 1
        
    except Exception as e:
        print(f"Error generating scenario {scenario_id}: {e}")
        continue

print(f"\nSuccessfully generated {scenario_id-1} sorghum scenarios in {OUTPUT_DIR}")
print("Fallback sowing is DISABLED - scenarios will only sow when consecutive rain patterns occur!")
print(f"Testing {len(rainfall_patterns)} different rainfall patterns for optimal sorghum sowing timing")

# Save the rain pattern mapping for analysis
mapping_file = os.path.join(OUTPUT_DIR, "sorghum_rain_pattern_mapping.json")
with open(mapping_file, "w") as f:
    json.dump(rain_pattern_mapping, f, indent=2)
print(f"Rain pattern mapping saved to: {mapping_file}")