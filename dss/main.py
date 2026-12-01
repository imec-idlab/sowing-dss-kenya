# main.py

import time
import logging
import os
from config import PATHS

# Configure logging
log_path = os.path.join(PATHS['logs_dir'], 'simulation.log')
os.makedirs(os.path.dirname(log_path), exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(log_path),
        logging.StreamHandler()
    ]
)

logger = logging.getLogger(__name__)

def main():
    """Main application entry point"""
    logger.info("Starting Farmer Recommendation System - Iteration 4")
    
    try:
        from simulation_controller import SimulationController
        controller = SimulationController()
        controller.start_simulation()
    except KeyboardInterrupt:
        logger.info("Simulation stopped by user")
    except Exception as e:
        logger.error(f"Simulation failed: {e}")
        import traceback
        traceback.print_exc()
        logger.info("Restarting in 60 seconds...")
        time.sleep(60)
        main()

if __name__ == "__main__":
    main()