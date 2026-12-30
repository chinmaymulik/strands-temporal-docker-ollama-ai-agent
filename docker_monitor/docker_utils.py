"""
Docker SDK helpers used by the simple and Temporal Docker monitor agents.
"""

from __future__ import annotations

import logging

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import docker

from docker.errors import DockerException, NotFound

from config import (
    CPU_THRESHOLD_PERCENT,
    DOCKER_TIMEOUT,
    MEMORY_THRESHOLD_PERCENT,
    RESTART_COUNT_THRESHOLD,
)


logger = logging.getLogger(__name__)


# ============================================================
# CUSTOM EXCEPTIONS
# ============================================================

class DockerConnectionError(RuntimeError):
    """Raised when the Docker daemon cannot be reached."""


class ContainerNotFoundError(RuntimeError):
    """Raised when a container cannot be found."""

    def __init__(self, container_name: str):
        self.container_name = container_name
        super().__init__(
            f"Container '{container_name}' was not found"
        )


class AmbiguousContainerError(RuntimeError):
    """Raised when a container name matches multiple containers."""


# ============================================================
# CONTAINER INFORMATION
# ============================================================

@dataclass
class ContainerInfo:

    id: str
    name: str
    status: str
    image: str
    created: datetime

    started: Optional[datetime] = None

    ports: Dict[str, List[str]] = field(
        default_factory=dict
    )

    labels: Dict[str, str] = field(
        default_factory=dict
    )

    def format_summary(self) -> str:

        uptime = "not started"

        if self.started:

            now = datetime.now(
                self.started.tzinfo or timezone.utc
            )

            seconds = max(
                0,
                int((now - self.started).total_seconds())
            )

            if seconds < 3600:
                uptime = f"{seconds // 60} minutes"

            elif seconds < 86400:
                uptime = f"{seconds // 3600} hours"

            else:
                uptime = f"{seconds // 86400} days"

        ports = ", ".join(
            f"{container_port}->{', '.join(bindings)}"
            for container_port, bindings in self.ports.items()
        ) or "none"

        return (
            f"Container: {self.name} ({self.id})\n"
            f"  Status: {self.status}\n"
            f"  Image: {self.image}\n"
            f"  Uptime: {uptime}\n"
            f"  Ports: {ports}"
        )


# ============================================================
# CONTAINER HEALTH INFORMATION
# ============================================================

@dataclass
class HealthStatus:

    container_name: str

    # None means health cannot be confirmed.
    is_healthy: Optional[bool]

    status: str

    health_check_status: Optional[str] = None

    cpu_percent: Optional[float] = None

    memory_percent: Optional[float] = None

    restart_count: int = 0

    last_restart: Optional[datetime] = None

    issues: List[str] = field(
        default_factory=list
    )

    def to_dict(self) -> dict:

        return {
            "container_name": self.container_name,
            "is_healthy": self.is_healthy,
            "status": self.status,
            "health_check_status": self.health_check_status,
            "cpu_percent": self.cpu_percent,
            "memory_percent": self.memory_percent,
            "restart_count": self.restart_count,
            "last_restart": (
                self.last_restart.isoformat()
                if self.last_restart
                else None
            ),
            "issues": list(self.issues),
            "summary": self.format_summary(),
        }

    def format_summary(self) -> str:

        if self.is_healthy is True:

            indicator = "✓"
            label = "HEALTHY"

        elif self.is_healthy is False:

            indicator = "✗"
            label = "UNHEALTHY"

        else:

            indicator = "?"
            label = "UNKNOWN"

        lines = [
            f"{indicator} {self.container_name}: {label}",
            f"  Container status: {self.status}",
        ]

        if self.health_check_status:

            lines.append(
                f"  Docker health check: {self.health_check_status}"
            )

        if self.cpu_percent is not None:

            lines.append(
                f"  CPU: {self.cpu_percent:.1f}%"
            )

        if self.memory_percent is not None:

            lines.append(
                f"  Memory: {self.memory_percent:.1f}%"
            )

        lines.append(
            f"  Restart count: {self.restart_count}"
        )

        if self.issues:

            lines.append(
                "  Notes: " + "; ".join(self.issues)
            )

        return "\n".join(lines)


# ============================================================
# OPERATION RESULT
# ============================================================

@dataclass
class OperationResult:

    operation: str

    success: bool

    data: Any = None

    error: Optional[str] = None

    timestamp: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    def to_dict(self) -> dict:

        return {
            "operation": self.operation,
            "success": self.success,
            "data": self.data,
            "error": self.error,
            "timestamp": self.timestamp.isoformat(),
        }

    def format_summary(self) -> str:

        label = (
            "Success"
            if self.success
            else "Failed"
        )

        result = (
            f"Operation: {self.operation} - {label}"
        )

        if self.error:

            result += f"\nError: {self.error}"

        return result


# ============================================================
# DOCKER DATETIME PARSER
# ============================================================

def _parse_docker_datetime(
    value: Optional[str]
) -> Optional[datetime]:

    if not value or value == "0001-01-01T00:00:00Z":

        return None

    try:

        parsed = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )

        return (
            parsed
            if parsed.tzinfo
            else parsed.replace(tzinfo=timezone.utc)
        )

    except (TypeError, ValueError):

        return None


# ============================================================
# DOCKER CLIENT WRAPPER
# ============================================================

class DockerClientWrapper:
    """
    Docker SDK wrapper with consistent error handling.

    On Windows Docker Desktop, docker.from_env() normally
    uses the default named pipe when DOCKER_HOST is unset.
    """

    def __init__(self) -> None:

        try:

            self.client = docker.from_env(
                timeout=DOCKER_TIMEOUT
            )

            self.client.ping()

            logger.info(
                "Connected to Docker daemon"
            )

        except DockerException as exc:

            logger.exception(
                "Could not connect to Docker daemon"
            )

            raise DockerConnectionError(
                "Docker daemon is not accessible. "
                "Start Docker Desktop and wait until it is running."
            ) from exc

    def __enter__(self) -> "DockerClientWrapper":

        return self

    def __exit__(
        self,
        exc_type,
        exc_value,
        traceback
    ) -> None:

        self.close()

    def close(self) -> None:

        try:

            self.client.close()

        except Exception:

            logger.debug(
                "Ignoring error while closing Docker client",
                exc_info=True
            )

    # --------------------------------------------------------
    # NORMALISE DOCKER FILTERS
    # --------------------------------------------------------

    @staticmethod
    def _normalise_filters(
        filters: Optional[dict]
    ) -> Optional[dict]:

        if not filters:

            return filters

        normalised = dict(filters)

        # Docker uses 'exited', not 'stopped'.
        if str(
            normalised.get("status", "")
        ).lower() == "stopped":

            normalised["status"] = "exited"

        return normalised

    # --------------------------------------------------------
    # GET CONTAINERS
    # --------------------------------------------------------

    def get_containers(
        self,
        all: bool = True,
        filters: Optional[dict] = None
    ) -> List[ContainerInfo]:

        try:

            containers = self.client.containers.list(
                all=all,
                filters=self._normalise_filters(filters)
            )

            return [
                self._container_to_info(container)
                for container in containers
            ]

        except DockerException as exc:

            logger.exception(
                "Failed to list containers"
            )

            raise DockerConnectionError(
                "Failed to retrieve the container list"
            ) from exc

    # --------------------------------------------------------
    # CONVERT DOCKER OBJECT TO CONTAINER INFO
    # --------------------------------------------------------

    def _container_to_info(
        self,
        container
    ) -> ContainerInfo:

        attrs = container.attrs or {}

        state = attrs.get(
            "State",
            {}
        ) or {}

        created = (
            _parse_docker_datetime(
                attrs.get("Created")
            )
            or datetime.now(timezone.utc)
        )

        started = _parse_docker_datetime(
            state.get("StartedAt")
        )

        port_map: Dict[str, List[str]] = {}

        bindings = (
            attrs.get("NetworkSettings", {})
            or {}
        ).get("Ports", {}) or {}

        for container_port, host_bindings in bindings.items():

            if host_bindings:

                port_map[container_port] = [
                    (
                        f"{binding.get('HostIp', '0.0.0.0')}:"
                        f"{binding.get('HostPort', '')}"
                    )
                    for binding in host_bindings
                ]

        image_tags = (
            getattr(container.image, "tags", None)
            or []
        )

        image_id = getattr(
            container.image,
            "id",
            "unknown"
        )

        image = (
            image_tags[0]
            if image_tags
            else str(image_id)[:12]
        )

        return ContainerInfo(
            id=str(container.id)[:12],
            name=container.name,
            status=container.status,
            image=image,
            created=created,
            started=started,
            ports=port_map,
            labels=dict(
                getattr(container, "labels", {}) or {}
            ),
        )

    # --------------------------------------------------------
    # RESOLVE CONTAINER BY NAME OR ID
    # --------------------------------------------------------

    def _resolve_container(
        self,
        container_name: str
    ):

        if not container_name or not container_name.strip():

            raise ContainerNotFoundError(
                container_name or "<empty>"
            )

        query = container_name.strip().lstrip("/")

        try:

            return self.client.containers.get(query)

        except NotFound:

            pass

        except DockerException as exc:

            raise DockerConnectionError(
                f"Failed looking up container '{query}'"
            ) from exc

        try:

            matches = self.client.containers.list(
                all=True,
                filters={"name": query}
            )

        except DockerException as exc:

            raise DockerConnectionError(
                "Failed to search Docker containers"
            ) from exc

        exact = [
            container
            for container in matches
            if container.name.lstrip("/").lower() == query.lower()
        ]

        if len(exact) == 1:

            return exact[0]

        if len(exact) > 1:

            raise AmbiguousContainerError(
                f"More than one container matches '{query}': "
                f"{', '.join(c.name for c in exact)}"
            )

        partial = [
            container
            for container in matches
            if query.lower() in container.name.lstrip("/").lower()
        ]

        if len(partial) == 1:

            return partial[0]

        if len(partial) > 1:

            raise AmbiguousContainerError(
                f"'{query}' matches multiple containers: "
                f"{', '.join(c.name for c in partial)}. "
                "Use the full name."
            )

        raise ContainerNotFoundError(query)

    # --------------------------------------------------------
    # RETRIEVE CONTAINER LOGS
    # --------------------------------------------------------

    def get_container_logs(
        self,
        container_name: str,
        lines: int = 100,
        since: Optional[str] = None
    ) -> str:

        lines = max(
            1,
            min(int(lines), 10000)
        )

        try:

            container = self._resolve_container(
                container_name
            )

            log_kwargs = {
                "tail": lines,
                "timestamps": True
            }

            if since:

                log_kwargs["since"] = since

            logs = container.logs(**log_kwargs)

            if isinstance(logs, bytes):

                return logs.decode(
                    "utf-8",
                    errors="replace"
                )

            return str(logs or "")

        except ContainerNotFoundError:

            raise

        except AmbiguousContainerError:

            raise

        except DockerException as exc:

            logger.exception(
                "Failed to retrieve logs for %s",
                container_name
            )

            raise DockerConnectionError(
                f"Failed to retrieve logs from container '{container_name}'"
            ) from exc

    # --------------------------------------------------------
    # RESTART OR START CONTAINER
    # --------------------------------------------------------

    def restart_container(
        self,
        container_name: str,
        timeout: int = 10
    ) -> bool:

        try:

            container = self._resolve_container(
                container_name
            )

            container.reload()

            if container.status == "running":

                container.restart(
                    timeout=timeout
                )

            else:

                # Start an exited/stopped container.
                container.start()

            container.reload()

            if container.status == "running":

                logger.info(
                    "Container %s is running after restart/start",
                    container.name
                )

                return True

            logger.warning(
                "Container %s is in state %s after restart/start",
                container.name,
                container.status
            )

            return False

        except (
            ContainerNotFoundError,
            AmbiguousContainerError
        ):

            raise

        except DockerException as exc:

            logger.exception(
                "Failed to restart container %s",
                container_name
            )

            raise DockerConnectionError(
                f"Failed to restart container '{container_name}'"
            ) from exc

    # --------------------------------------------------------
    # CHECK CONTAINER HEALTH
    # --------------------------------------------------------

    def check_container_health(
        self,
        container_name: str
    ) -> HealthStatus:

        try:

            container = self._resolve_container(
                container_name
            )

            container.reload()

            state = (
                container.attrs.get("State", {})
                or {}
            )

            status = container.status

            issues: List[str] = []

            restart_count = int(
                state.get("RestartCount", 0) or 0
            )

            started = _parse_docker_datetime(
                state.get("StartedAt")
            )

            if status != "running":

                is_healthy: Optional[bool] = False

                issues.append(
                    f"Container is '{status}', not running"
                )

            else:

                is_healthy = None

            health = state.get("Health") or {}

            health_check_status = (
                health.get("Status")
                if health
                else None
            )

            if health_check_status == "healthy":

                is_healthy = (
                    True
                    if is_healthy is not False
                    else False
                )

            elif health_check_status == "unhealthy":

                is_healthy = False

                issues.append(
                    "Docker HEALTHCHECK reports unhealthy"
                )

            elif health_check_status == "starting":

                if is_healthy is not False:

                    is_healthy = None

                issues.append(
                    "Docker HEALTHCHECK is still starting"
                )

            elif status == "running" and not health:

                issues.append(
                    "No Docker HEALTHCHECK is configured; "
                    "application health is unknown"
                )

            # Check excessive restart count.
            if restart_count >= RESTART_COUNT_THRESHOLD:

                is_healthy = False

                issues.append(
                    f"High restart count: {restart_count}"
                )

            cpu_percent = None
            memory_percent = None

            # Collect resource statistics for running containers.
            if status == "running":

                try:

                    stats = container.stats(
                        stream=False
                    )

                    cpu_stats = (
                        stats.get("cpu_stats", {})
                        or {}
                    )

                    precpu_stats = (
                        stats.get("precpu_stats", {})
                        or {}
                    )

                    cpu_usage = (
                        cpu_stats.get("cpu_usage", {})
                        or {}
                    )

                    pre_cpu_usage = (
                        precpu_stats.get("cpu_usage", {})
                        or {}
                    )

                    cpu_delta = (
                        int(cpu_usage.get("total_usage", 0))
                        - int(pre_cpu_usage.get("total_usage", 0))
                    )

                    system_delta = (
                        int(cpu_stats.get("system_cpu_usage", 0))
                        - int(precpu_stats.get("system_cpu_usage", 0))
                    )

                    cpu_count = int(
                        cpu_stats.get("online_cpus")
                        or len(
                            cpu_usage.get("percpu_usage", []) or []
                        )
                        or 1
                    )

                    if system_delta > 0 and cpu_delta >= 0:

                        cpu_percent = (
                            cpu_delta / system_delta
                        ) * cpu_count * 100.0

                        if cpu_percent > CPU_THRESHOLD_PERCENT:

                            is_healthy = False

                            issues.append(
                                f"High CPU usage: {cpu_percent:.1f}%"
                            )

                    memory_stats = (
                        stats.get("memory_stats", {})
                        or {}
                    )

                    memory_usage = int(
                        memory_stats.get("usage", 0) or 0
                    )

                    memory_limit = int(
                        memory_stats.get("limit", 0) or 0
                    )

                    if memory_limit > 0:

                        memory_percent = (
                            memory_usage / memory_limit
                        ) * 100.0

                        if memory_percent > MEMORY_THRESHOLD_PERCENT:

                            is_healthy = False

                            issues.append(
                                f"High memory usage: {memory_percent:.1f}%"
                            )

                except (
                    DockerException,
                    KeyError,
                    TypeError,
                    ValueError,
                    ZeroDivisionError
                ) as exc:

                    logger.debug(
                        "Resource stats unavailable for %s: %s",
                        container_name,
                        exc
                    )

                    issues.append(
                        "CPU/memory metrics unavailable for this sample"
                    )

            return HealthStatus(
                container_name=container.name,
                is_healthy=is_healthy,
                status=status,
                health_check_status=(
                    health_check_status or "not configured"
                ),
                cpu_percent=cpu_percent,
                memory_percent=memory_percent,
                restart_count=restart_count,
                last_restart=started,
                issues=issues,
            )

        except (
            ContainerNotFoundError,
            AmbiguousContainerError
        ):

            raise

        except DockerException as exc:

            logger.exception(
                "Failed health check for %s",
                container_name
            )

            raise DockerConnectionError(
                f"Failed to check health for container '{container_name}'"
            ) from exc