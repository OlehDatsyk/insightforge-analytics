"""Entry point of the job process: python -m app.jobs.run <job id>"""

import logging
import sys
import uuid

if __name__ == "__main__":
    from app.jobs.handlers import run_job

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    run_job(uuid.UUID(sys.argv[1]))
