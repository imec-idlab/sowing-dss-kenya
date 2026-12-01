# main.py
#
#   python main.py            real-time mode: one simulated day every SIMULATION_CONFIG['time_scale'] s
#   python main.py --batch    run the whole period back-to-back (used for the experiments)
#
# Strategy, dates, weather files and SMS mode are set with environment variables
# (see config.py and .env.example).

import argparse
import logging

import config  # noqa: F401  (configures logging)

logger = logging.getLogger(__name__)


def main():
    parser = argparse.ArgumentParser(description="Sowing decision support simulation")
    parser.add_argument('--batch', action='store_true', help='run the full period without real-time delay')
    args = parser.parse_args()

    from simulation_controller import SimulationController
    controller = SimulationController()
    if args.batch:
        controller.run_to_completion()
    else:
        controller.start_simulation()


if __name__ == "__main__":
    main()
