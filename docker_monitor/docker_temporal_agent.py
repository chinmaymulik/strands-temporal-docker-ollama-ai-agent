"""
Temporal Docker monitor using local Ollama/Qwen for intent planning.

The LLM runs only inside an Activity. Workflow code stays deterministic
and executes only a validated list of Docker operations.
"""

from __future__ import annotations

import json
import logging
import re

from datetime import timedelta
from typing import List, Optional

from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError


logger = logging.getLogger(__name__)


# ============================================================
# ALLOWED DOCKER OPERATIONS
# ============================================================

_ALLOWED_OPERATIONS = {
    "status",
    "health",
    "logs",
    "analyze_logs",
    "restart",
    "health_then_restart",
}

_CONTAINER_NAME_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$"
)

_STATUS_FILTERS = {
    "running",
    "stopped",
    "paused",
    "exited",
    "restarting",
    "created",
    "dead",
    "removing",
}


# ============================================================
# JSON EXTRACTION
# ============================================================

def _extract_json_object(text: str) -> dict:
    """Extract a JSON object from a model response."""

    cleaned = (text or "").strip()

    cleaned = re.sub(
        r"^```(?:json)?\s*",
        "",
        cleaned,
        flags=re.IGNORECASE
    )

    cleaned = re.sub(
        r"\s*```$",
        "",
        cleaned
    )

    start = cleaned.find("{")
    end = cleaned.rfind("}")

    if start < 0 or end < start:
        raise ValueError(
            f"Model did not return a JSON object: {cleaned[:300]!r}"
        )

    parsed = json.loads(cleaned[start:end + 1])

    if not isinstance(parsed, dict):
        raise ValueError(
            "Model response must be a JSON object"
        )

    return parsed


# ============================================================
# VALIDATE AI GENERATED OPERATIONS
# ============================================================

def _validate_plan(payload: dict) -> dict:
    """Validate the model's plan before Docker execution."""

    actions = payload.get("actions")

    if not isinstance(actions, list) or not actions:
        raise ValueError(
            "Plan must contain a non-empty actions list"
        )

    if len(actions) > 5:
        raise ValueError(
            "A request may contain at most five Docker operations"
        )

    validated = []

    for index, action in enumerate(actions):

        if not isinstance(action, dict):
            raise ValueError(
                f"Action {index + 1} must be an object"
            )

        operation = str(
            action.get("operation", "")
        ).strip().lower()

        if operation not in _ALLOWED_OPERATIONS:
            raise ValueError(
                f"Unsupported operation: {operation!r}"
            )

        target = action.get("target")

        if target is not None:

            target = str(target).strip().lstrip("/")

            if target.lower() == "all":
                target = None

            elif (
                operation == "status"
                and target.lower() in _STATUS_FILTERS
            ):
                target = target.lower()

            elif not _CONTAINER_NAME_RE.fullmatch(target):
                raise ValueError(
                    f"Invalid container name/filter: {target!r}"
                )

        if operation in {
            "logs",
            "analyze_logs",
            "restart",
            "health_then_restart"
        } and not target:

            raise ValueError(
                f"Operation '{operation}' requires a container name"
            )

        lines = action.get("lines", 100)

        try:
            lines = int(lines)
        except (TypeError, ValueError):
            lines = 100

        lines = max(1, min(lines, 500))

        item = {
            "operation": operation,
            "target": target
        }

        if operation in {"logs", "analyze_logs"}:
            item["lines"] = lines

        validated.append(item)

    return {
        "actions": validated
    }


# ============================================================
# ACTIVITY 1: AI ORCHESTRATOR USING LOCAL OLLAMA
# ============================================================

@activity.defn
async def ai_orchestrator_activity(task: str) -> str:
    """
    Convert natural-language Docker requests into validated JSON operations.

    Uses local Qwen through Ollama instead of AWS Bedrock.
    """

    from config import (
        OLLAMA_HOST,
        OLLAMA_KEEP_ALIVE,
        OLLAMA_MODEL
    )

    from strands import Agent
    from strands.models.ollama import OllamaModel

    activity.logger.info(
        "Planning Docker task with Ollama model %s",
        OLLAMA_MODEL
    )

    system_prompt = """
You are a careful Docker operations planner.

Convert the user's request into ONE JSON object.
Return JSON ONLY.
Do not execute Docker operations.

Required schema:

{
  "actions": [
    {
      "operation": "status",
      "target": null,
      "lines": 100
    }
  ]
}

ALLOWED OPERATIONS:

1. status
2. health
3. logs
4. analyze_logs
5. restart
6. health_then_restart

EXAMPLES:

List all containers:

{"actions":[
  {"operation":"status","target":null}
]}

Show running containers:

{"actions":[
  {"operation":"status","target":"running"}
]}

Show stopped containers:

{"actions":[
  {"operation":"status","target":"stopped"}
]}

Check one container:

{"actions":[
  {"operation":"health","target":"demo-nginx"}
]}

Check all container health:

{"actions":[
  {"operation":"health","target":null}
]}

Retrieve logs:

{"actions":[
  {"operation":"logs","target":"demo-logger","lines":100}
]}

Analyze logs:

{"actions":[
  {"operation":"analyze_logs","target":"demo-logger","lines":100}
]}

Restart a container:

{"actions":[
  {"operation":"restart","target":"demo-redis"}
]}

Check health and restart ONLY if unhealthy:

{"actions":[
  {"operation":"health_then_restart","target":"demo-nginx"}
]}

Check health and retrieve logs:

{"actions":[
  {"operation":"health","target":"demo-nginx"},
  {"operation":"logs","target":"demo-nginx","lines":100}
]}

IMPORTANT RULES:

- Never invent a container name.
- Use the name supplied by the user.
- If the user says only 'redis' and the container is named
  'demo-redis', use 'redis'. The Docker layer can resolve a
  unique partial name.
- Never restart a container unless explicitly requested
  or the user requests a conditional restart.
- For conditional restart, use health_then_restart.
- Do not create a separate unconditional restart action
  for conditional restart requests.
- For general container inspection, use status.
- Return between one and five actions.
- Do not return Markdown.
- Do not provide explanations outside the JSON.
"""

    try:

        model = OllamaModel(
            host=OLLAMA_HOST,
            model_id=OLLAMA_MODEL,
            temperature=0.0,
            max_tokens=350,
            keep_alive=OLLAMA_KEEP_ALIVE,
            additional_args={
                "think": False
            },
        )

        agent = Agent(
            model=model,
            system_prompt=system_prompt
        )

        result = await agent.invoke_async(task)

        plan_text = str(result).strip()

        validated = _validate_plan(
            _extract_json_object(plan_text)
        )

        plan_json = json.dumps(
            validated,
            separators=(",", ":")
        )

        activity.logger.info(
            "Validated Docker operation plan: %s",
            plan_json
        )

        return plan_json

    except Exception as exc:

        activity.logger.exception(
            "Ollama could not produce a valid Docker plan"
        )

        raise ApplicationError(
            f"Could not create a safe Docker operation plan: {exc}",
            non_retryable=True
        ) from exc


# ============================================================
# ACTIVITY 2: GET CONTAINER STATUS
# ============================================================

@activity.defn
async def get_container_status_activity(
    filter_by: Optional[str] = None
) -> str:

    from docker_monitor.docker_utils import (
        DockerClientWrapper,
        DockerConnectionError,
        ContainerNotFoundError,
        AmbiguousContainerError,
    )

    activity.logger.info(
        "Getting container status; filter=%s",
        filter_by
    )

    try:

        filters = None

        if filter_by:

            if filter_by.lower() in _STATUS_FILTERS:
                filters = {
                    "status": filter_by.lower()
                }

            else:
                filters = {
                    "name": filter_by
                }

        with DockerClientWrapper() as docker_client:

            containers = docker_client.get_containers(
                all=True,
                filters=filters
            )

        if not containers:

            return (
                f"No containers found matching '{filter_by}'"
                if filter_by
                else "No containers found on this system."
            )

        lines = [
            f"Found {len(containers)} container(s):"
        ]

        lines.extend(
            container.format_summary()
            for container in containers
        )

        return "\n\n".join(lines)

    except DockerConnectionError:

        activity.logger.exception(
            "Docker connection failed during status check"
        )

        raise

    except (
        ContainerNotFoundError,
        AmbiguousContainerError
    ) as exc:

        raise ApplicationError(
            str(exc),
            non_retryable=True
        ) from exc

    except Exception as exc:

        activity.logger.exception(
            "Container status operation failed"
        )

        raise ApplicationError(
            str(exc),
            non_retryable=True
        ) from exc


# ============================================================
# ACTIVITY 3: CHECK CONTAINER HEALTH
# ============================================================

@activity.defn
async def check_container_health_activity(
    container_name: Optional[str] = None
) -> dict:

    from docker_monitor.docker_utils import (
        DockerClientWrapper,
        DockerConnectionError,
        ContainerNotFoundError,
        AmbiguousContainerError,
    )

    activity.logger.info(
        "Checking container health; container=%s",
        container_name or "all"
    )

    try:

        with DockerClientWrapper() as docker_client:

            if container_name:

                health = docker_client.check_container_health(
                    container_name
                )

                return health.to_dict()

            containers = docker_client.get_containers(
                all=False
            )

            if not containers:

                return {
                    "is_healthy": None,
                    "summary": "No running containers found.",
                    "containers": []
                }

            health_results = [
                docker_client.check_container_health(
                    container.name
                ).to_dict()
                for container in containers
            ]

        healthy = sum(
            item["is_healthy"] is True
            for item in health_results
        )

        unhealthy = sum(
            item["is_healthy"] is False
            for item in health_results
        )

        unknown = sum(
            item["is_healthy"] is None
            for item in health_results
        )

        summary = (
            f"Health results for {len(health_results)} running "
            f"container(s): {healthy} healthy, "
            f"{unhealthy} unhealthy, {unknown} unknown."
        )

        return {
            "is_healthy": (
                False if unhealthy
                else (True if unknown == 0 else None)
            ),
            "summary": summary,
            "containers": health_results
        }

    except DockerConnectionError:

        activity.logger.exception(
            "Docker connection failed during health check"
        )

        raise

    except (
        ContainerNotFoundError,
        AmbiguousContainerError
    ) as exc:

        raise ApplicationError(
            str(exc),
            non_retryable=True
        ) from exc

    except Exception as exc:

        activity.logger.exception(
            "Container health check failed"
        )

        raise ApplicationError(
            str(exc),
            non_retryable=True
        ) from exc


# ============================================================
# ACTIVITY 4: RETRIEVE CONTAINER LOGS
# ============================================================

@activity.defn
async def get_container_logs_activity(
    container_name: str,
    lines: int = 100
) -> str:

    from docker_monitor.docker_utils import (
        DockerClientWrapper,
        DockerConnectionError,
        ContainerNotFoundError,
        AmbiguousContainerError,
    )

    activity.logger.info(
        "Retrieving %s log lines for %s",
        lines,
        container_name
    )

    try:

        with DockerClientWrapper() as docker_client:

            logs = docker_client.get_container_logs(
                container_name,
                lines=lines
            )

        if not logs.strip():

            return (
                f"No logs found for container '{container_name}'."
            )

        return (
            f"Last {lines} lines from '{container_name}':\n"
            f"{'=' * 60}\n"
            f"{logs}"
        )

    except DockerConnectionError:

        activity.logger.exception(
            "Docker connection failed during log retrieval"
        )

        raise

    except (
        ContainerNotFoundError,
        AmbiguousContainerError
    ) as exc:

        raise ApplicationError(
            str(exc),
            non_retryable=True
        ) from exc

    except Exception as exc:

        activity.logger.exception(
            "Log retrieval failed"
        )

        raise ApplicationError(
            str(exc),
            non_retryable=True
        ) from exc


# ============================================================
# ACTIVITY 5: ANALYZE CONTAINER LOGS
# ============================================================

@activity.defn
async def analyze_container_logs_activity(
    container_name: str,
    lines: int = 100
) -> str:
    """
    Produce a transparent, rule-based summary of recent container logs.

    This activity counts common log levels and displays recent matching lines.
    It does not claim to provide a complete root-cause diagnosis.
    """

    from docker_monitor.docker_utils import (
        DockerClientWrapper,
        DockerConnectionError,
        ContainerNotFoundError,
        AmbiguousContainerError,
    )

    activity.logger.info(
        "Analyzing %s log lines for %s",
        lines,
        container_name
    )

    try:

        with DockerClientWrapper() as docker_client:

            logs = docker_client.get_container_logs(
                container_name,
                lines=lines
            )

        if not logs.strip():

            return (
                f"No logs found for container '{container_name}'."
            )

        log_lines = [
            line
            for line in logs.splitlines()
            if line.strip()
        ]

        error_re = re.compile(
            r"\b(error|err|exception|traceback|fatal)\b",
            re.IGNORECASE
        )

        warning_re = re.compile(
            r"\b(warn|warning)\b",
            re.IGNORECASE
        )

        info_re = re.compile(
            r"\binfo\b",
            re.IGNORECASE
        )

        debug_re = re.compile(
            r"\bdebug\b",
            re.IGNORECASE
        )

        errors = [
            line for line in log_lines
            if error_re.search(line)
        ]

        warnings = [
            line for line in log_lines
            if warning_re.search(line)
        ]

        info_count = sum(
            bool(info_re.search(line))
            for line in log_lines
        )

        debug_count = sum(
            bool(debug_re.search(line))
            for line in log_lines
        )

        report = [
            f"Rule-based log analysis for '{container_name}' "
            f"(last {len(log_lines)} non-empty lines)",
            f"INFO: {info_count}",
            f"WARNING: {len(warnings)}",
            f"ERROR/EXCEPTION/FATAL: {len(errors)}",
        ]

        if errors:

            report.append("Recent error lines:")

            report.extend(
                f"  - {line[:400]}"
                for line in errors[-5:]
            )

        if warnings:

            report.append("Recent warning lines:")

            report.extend(
                f"  - {line[:400]}"
                for line in warnings[-3:]
            )

        report.append(
            f"DEBUG: {debug_count}"
        )

        if errors:

            report.append(
                "Assessment: errors were found; "
                "review the messages above."
            )

        elif warnings:

            report.append(
                "Assessment: no matching errors were found, "
                "but warnings are present."
            )

        else:

            report.append(
                "Assessment: no matching error or warning "
                "keywords were found in this sample."
            )

        report.append(
            "Note: this is keyword-based log analysis, "
            "not a complete application-level diagnosis."
        )

        return "\n".join(report)

    except DockerConnectionError:

        activity.logger.exception(
            "Docker connection failed during log analysis"
        )

        raise

    except (
        ContainerNotFoundError,
        AmbiguousContainerError
    ) as exc:

        raise ApplicationError(
            str(exc),
            non_retryable=True
        ) from exc

    except Exception as exc:

        activity.logger.exception(
            "Log analysis failed"
        )

        raise ApplicationError(
            str(exc),
            non_retryable=True
        ) from exc


# ============================================================
# ACTIVITY 6: RESTART CONTAINER
# ============================================================

@activity.defn
async def restart_container_activity(
    container_name: str
) -> str:

    from docker_monitor.docker_utils import (
        DockerClientWrapper,
        DockerConnectionError,
        ContainerNotFoundError,
        AmbiguousContainerError,
    )

    activity.logger.warning(
        "Restart requested for container %s",
        container_name
    )

    try:

        with DockerClientWrapper() as docker_client:

            success = docker_client.restart_container(
                container_name
            )

        if success:

            return (
                f"Successfully restarted/started container "
                f"'{container_name}'. Docker reports it is running."
            )

        return (
            f"Container '{container_name}' was restarted/started, "
            f"but Docker did not report it as running afterwards."
        )

    except DockerConnectionError:

        activity.logger.exception(
            "Docker connection failed during restart"
        )

        raise

    except (
        ContainerNotFoundError,
        AmbiguousContainerError
    ) as exc:

        raise ApplicationError(
            str(exc),
            non_retryable=True
        ) from exc

    except Exception as exc:

        activity.logger.exception(
            "Container restart failed"
        )

        raise ApplicationError(
            str(exc),
            non_retryable=True
        ) from exc


# ============================================================
# TEMPORAL WORKFLOW
# ============================================================

@workflow.defn
class DockerMonitorWorkflow:
    """
    Orchestrates validated Docker actions with Temporal durability and retries.
    """

    @workflow.run
    async def run(self, task: str) -> str:

        workflow.logger.info(
            "Starting Docker monitor workflow for task: %s",
            task
        )

        # Step 1: Ask local Qwen to plan the Docker operation.
        plan_json = await workflow.execute_activity(
            ai_orchestrator_activity,
            task,
            start_to_close_timeout=timedelta(seconds=150),
            retry_policy=RetryPolicy(
                maximum_attempts=2,
                initial_interval=timedelta(seconds=2),
                maximum_interval=timedelta(seconds=5),
                backoff_coefficient=2.0,
            ),
        )

        # Step 2: Parse the validated plan.
        plan = json.loads(plan_json)

        actions = plan["actions"]

        workflow.logger.info(
            "Executing validated plan: %s",
            plan_json
        )

        results: List[str] = []

        # Step 3: Execute the requested Docker operations.
        for action in actions:

            operation = action["operation"]
            target = action.get("target")
            lines = int(action.get("lines", 100))

            try:

                # --------------------------------------------
                # STATUS
                # --------------------------------------------

                if operation == "status":

                    result = await workflow.execute_activity(
                        get_container_status_activity,
                        target,
                        start_to_close_timeout=timedelta(seconds=30),
                        retry_policy=RetryPolicy(
                            maximum_attempts=3
                        ),
                    )

                    results.append(result)

                # --------------------------------------------
                # HEALTH
                # --------------------------------------------

                elif operation == "health":

                    result = await workflow.execute_activity(
                        check_container_health_activity,
                        target,
                        start_to_close_timeout=timedelta(seconds=45),
                        retry_policy=RetryPolicy(
                            maximum_attempts=3
                        ),
                    )

                    results.append(
                        result.get(
                            "summary",
                            json.dumps(result, indent=2)
                        )
                    )

                    if not target:

                        for item in result.get("containers", []):

                            results.append(
                                item.get(
                                    "summary",
                                    json.dumps(item)
                                )
                            )

                # --------------------------------------------
                # LOG RETRIEVAL
                # --------------------------------------------

                elif operation == "logs":

                    result = await workflow.execute_activity(
                        get_container_logs_activity,
                        args=[target, lines],
                        start_to_close_timeout=timedelta(seconds=30),
                        retry_policy=RetryPolicy(
                            maximum_attempts=2
                        ),
                    )

                    results.append(result)

                # --------------------------------------------
                # LOG ANALYSIS
                # --------------------------------------------

                elif operation == "analyze_logs":

                    result = await workflow.execute_activity(
                        analyze_container_logs_activity,
                        args=[target, lines],
                        start_to_close_timeout=timedelta(seconds=45),
                        retry_policy=RetryPolicy(
                            maximum_attempts=2
                        ),
                    )

                    results.append(result)

                # --------------------------------------------
                # EXPLICIT RESTART
                # --------------------------------------------

                elif operation == "restart":

                    result = await workflow.execute_activity(
                        restart_container_activity,
                        target,
                        start_to_close_timeout=timedelta(seconds=60),
                        retry_policy=RetryPolicy(
                            maximum_attempts=2,
                            initial_interval=timedelta(seconds=3),
                            maximum_interval=timedelta(seconds=10),
                            backoff_coefficient=2.0,
                        ),
                    )

                    results.append(result)

                # --------------------------------------------
                # CONDITIONAL RESTART
                # --------------------------------------------

                elif operation == "health_then_restart":

                    health = await workflow.execute_activity(
                        check_container_health_activity,
                        target,
                        start_to_close_timeout=timedelta(seconds=45),
                        retry_policy=RetryPolicy(
                            maximum_attempts=3
                        ),
                    )

                    results.append(
                        health.get(
                            "summary",
                            json.dumps(health)
                        )
                    )

                    if health.get("is_healthy") is False:

                        restart_result = await workflow.execute_activity(
                            restart_container_activity,
                            target,
                            start_to_close_timeout=timedelta(seconds=60),
                            retry_policy=RetryPolicy(
                                maximum_attempts=2
                            ),
                        )

                        results.append(
                            "Health was confirmed unhealthy. "
                            + restart_result
                        )

                    elif health.get("is_healthy") is None:

                        results.append(
                            "No automatic restart was performed "
                            "because Docker could not confirm health "
                            "(for example, no HEALTHCHECK is configured)."
                        )

                    else:

                        results.append(
                            "No restart was needed because the "
                            "container was reported healthy."
                        )

            except Exception as exc:

                workflow.logger.exception(
                    "Docker operation %s failed",
                    operation
                )

                results.append(
                    f"Operation '{operation}' for "
                    f"'{target or 'all'}' failed: {exc}"
                )

        return (
            "\n\n".join(results)
            if results
            else "No Docker operations were executed."
        )