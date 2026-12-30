"""Shared configuration for the strands-temporal-agents repository."""

import os

# ============================================================
# TEMPORAL CONFIGURATION
# ============================================================

TEMPORAL_HOST = os.getenv(
    "TEMPORAL_HOST",
    "localhost:7233"
)

TASK_QUEUE = os.getenv(
    "TASK_QUEUE",
    "strands-temporal-agent-queue"
)

DOCKER_MONITOR_TASK_QUEUE = os.getenv(
    "DOCKER_MONITOR_TASK_QUEUE",
    "docker-monitor-queue"
)


# ============================================================
# LOCAL OLLAMA CONFIGURATION
# ============================================================

OLLAMA_HOST = os.getenv(
    "OLLAMA_HOST",
    "http://localhost:11434"
)

OLLAMA_MODEL = os.getenv(
    "OLLAMA_MODEL",
    "qwen3.5:4b"
)

OLLAMA_KEEP_ALIVE = os.getenv(
    "OLLAMA_KEEP_ALIVE",
    "10m"
)

OLLAMA_PLANNER_TIMEOUT_SECONDS = int(
    os.getenv(
        "OLLAMA_PLANNER_TIMEOUT_SECONDS",
        "120"
    )
)


# ============================================================
# DOCKER CONFIGURATION
# ============================================================

# Leave DOCKER_HOST unset on Windows Docker Desktop.
# Docker SDK will automatically use its default named pipe.

DOCKER_HOST = os.getenv("DOCKER_HOST") or None

DOCKER_TIMEOUT = int(
    os.getenv("DOCKER_TIMEOUT", "30")
)


# ============================================================
# OPERATION TIMEOUTS
# ============================================================

STATUS_CHECK_TIMEOUT = int(
    os.getenv("STATUS_CHECK_TIMEOUT", "20")
)

HEALTH_CHECK_TIMEOUT = int(
    os.getenv("HEALTH_CHECK_TIMEOUT", "30")
)

LOG_RETRIEVAL_TIMEOUT = int(
    os.getenv("LOG_RETRIEVAL_TIMEOUT", "20")
)

RESTART_TIMEOUT = int(
    os.getenv("RESTART_TIMEOUT", "45")
)

AI_ORCHESTRATOR_TIMEOUT = int(
    os.getenv(
        "AI_ORCHESTRATOR_TIMEOUT",
        str(OLLAMA_PLANNER_TIMEOUT_SECONDS + 30)
    )
)


# ============================================================
# HEALTH MONITORING THRESHOLDS
# ============================================================

CPU_THRESHOLD_PERCENT = float(
    os.getenv("CPU_THRESHOLD_PERCENT", "90")
)

MEMORY_THRESHOLD_PERCENT = float(
    os.getenv("MEMORY_THRESHOLD_PERCENT", "90")
)

RESTART_COUNT_THRESHOLD = int(
    os.getenv("RESTART_COUNT_THRESHOLD", "5")
)


# ============================================================
# OTHER REPOSITORY COMPATIBILITY SETTINGS
# ============================================================

# Retained for other examples in the repository.
# Docker Monitor itself uses Ollama instead of Bedrock.

AWS_REGION = os.getenv(
    "AWS_REGION",
    "ap-south-1"
)

BEDROCK_MODEL_ID = os.getenv(
    "BEDROCK_MODEL_ID",
    "global.anthropic.claude-sonnet-4-6"
)

WEATHER_TIMEOUT = int(
    os.getenv("WEATHER_TIMEOUT", "15")
)