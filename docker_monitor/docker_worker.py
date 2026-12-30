"""
Temporal worker for the Docker monitoring workflow.
"""

from __future__ import annotations

import asyncio
import logging
import sys

from pathlib import Path

from temporalio.client import Client
from temporalio.worker import Worker


# ============================================================
# ADD REPOSITORY ROOT TO PYTHON PATH
# ============================================================

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent

if str(REPOSITORY_ROOT) not in sys.path:

    sys.path.insert(
        0,
        str(REPOSITORY_ROOT)
    )


# ============================================================
# IMPORT CONFIGURATION
# ============================================================

from config import (  # noqa: E402
    DOCKER_MONITOR_TASK_QUEUE,
    TEMPORAL_HOST
)


# ============================================================
# IMPORT WORKFLOW AND ACTIVITIES
# ============================================================

from docker_monitor.docker_temporal_agent import (  # noqa: E402
    DockerMonitorWorkflow,
    ai_orchestrator_activity,
    analyze_container_logs_activity,
    check_container_health_activity,
    get_container_logs_activity,
    get_container_status_activity,
    restart_container_activity,
)


# ============================================================
# LOGGING CONFIGURATION
# ============================================================

logging.basicConfig(
    level=logging.INFO,
    format=(
        "%(asctime)s - %(name)s "
        "- %(levelname)s - %(message)s"
    ),
)

logger = logging.getLogger(
    "docker_monitor.worker"
)


# ============================================================
# START TEMPORAL WORKER
# ============================================================

async def main() -> None:

    logger.info(
        "Starting Docker Monitor Temporal Worker"
    )

    logger.info(
        "Temporal server: %s",
        TEMPORAL_HOST
    )

    logger.info(
        "Task queue: %s",
        DOCKER_MONITOR_TASK_QUEUE
    )

    # Connect to Temporal server.
    client = await Client.connect(
        TEMPORAL_HOST
    )

    # Register workflow and all Docker activities.
    worker = Worker(
        client,

        task_queue=DOCKER_MONITOR_TASK_QUEUE,

        workflows=[
            DockerMonitorWorkflow
        ],

        activities=[
            ai_orchestrator_activity,
            get_container_status_activity,
            check_container_health_activity,
            get_container_logs_activity,
            analyze_container_logs_activity,
            restart_container_activity,
        ],
    )

    logger.info(
        "Worker registered successfully."
    )

    logger.info(
        "Waiting for Docker monitoring workflows..."
    )

    logger.info(
        "Temporal UI: http://localhost:8233"
    )

    await worker.run()


# ============================================================
# APPLICATION ENTRY POINT
# ============================================================

if __name__ == "__main__":

    try:

        asyncio.run(main())

    except KeyboardInterrupt:

        logger.info(
            "Docker Monitor Worker stopped by user."
        )

    except Exception:

        logger.exception(
            "Docker Monitor Worker stopped with an error."
        )

        raise