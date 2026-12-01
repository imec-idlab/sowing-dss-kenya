# reset_system.py

import sqlite3
import os
from config import DB_PATHS

def reset_system():
    """Completely reset the system for it4"""
    print("Resetting system for iteration 4...")
    
    # Remove database files
    if os.path.exists(DB_PATHS['triggers_db']):
        os.remove(DB_PATHS['triggers_db'])
        print("Removed triggers database")
    
    if os.path.exists(DB_PATHS['apsim_outputs_db']):
        os.remove(DB_PATHS['apsim_outputs_db'])
        print("Removed APSIM outputs database")
    
    # Recreate directories
    os.makedirs(os.path.dirname(DB_PATHS['triggers_db']), exist_ok=True)
    
    print("System reset complete for it4")
    print("Now run: cd /home/konyango/apsim_project/it4 && python3 setup_environment.py")

if __name__ == "__main__":
    reset_system()