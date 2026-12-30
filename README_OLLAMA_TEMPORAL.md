# Local Ollama + Temporal Docker Monitor

> **A local-model adaptation of the Docker Monitor example in [`LondheShubham153/strands-temporal-agents`](https://github.com/LondheShubham153/strands-temporal-agents).**
>
> This document describes the local Ollama + Temporal changes maintained in this working copy. It is intentionally a separate file so the repository's original `README.md` remains unchanged.

## Overview

The Docker Monitor example accepts a natural-language request, uses a Strands agent to turn the request into Docker operations, and uses Temporal to orchestrate those operations.

In this local adaptation, the Docker Monitor's AI-planning step uses **Ollama running on the developer's computer** instead of Amazon Bedrock. The configured default model is **`qwen3.5:4b`**. Temporal remains responsible for workflow execution and activity scheduling; Docker SDK calls inspect and operate on local containers.

This local setup does not require AWS credentials, an AWS account, or Amazon Bedrock model access for the Docker Monitor path described here.

## What changed in this local adaptation

The following files were added or replaced for the local Ollama + Temporal Docker Monitor setup:

| File | Change |
|---|---|
| `config.py` | Adds local Ollama settings (`OLLAMA_HOST`, `OLLAMA_MODEL`, and related timeouts) and the Docker Monitor Temporal task queue setting. The file can retain other settings used by other examples in the repository. |
| `docker_monitor/docker_temporal_agent.py` | Uses `OllamaModel` with the configured local model for natural-language operation planning. Validates the model's structured plan before executing Docker actions. Registers workflow activities for status, health, log retrieval, keyword-based log analysis, and restart. Includes a conditional health-check/restart operation. |
| `docker_monitor/docker_utils.py` | Wraps Docker SDK operations; resolves container names; lists containers; retrieves logs; starts/restarts containers; maps the user-facing `stopped` filter to Docker's `exited` status; and distinguishes `healthy`, `unhealthy`, and `unknown` health states. |
| `docker_monitor/docker_worker.py` | Adds the Temporal worker entry point and registers `DockerMonitorWorkflow` and its activities on the `docker-monitor-queue` task queue. |

The existing `docker_monitor/docker_client.py` is kept as the client entry point. The existing repository `README.md` is not replaced by this document.

## Architecture

```text
User request
    |
    v
 docker_client.py
    |
    v
 Temporal Server (localhost:7233)
    |
    v
 docker_worker.py
    |
    v
 DockerMonitorWorkflow
    |
    +--> AI planning Activity --> Ollama (localhost:11434)
    |                              Qwen 3.5 4B
    |
    +--> Docker status Activity ----+
    +--> Docker health Activity ----+--> Docker Desktop Engine
    +--> Docker logs Activity ------+
    +--> Docker log analysis -------+
    +--> Docker restart Activity ---+
```

- **Ollama** runs the local language model and exposes its local API, normally at `http://localhost:11434`.
- **Qwen 3.5 4B** interprets the user's Docker request and proposes a structured operation plan.
- **Strands Agents** connects the model to the Python agent code.
- **Temporal** schedules the workflow and activities and records workflow execution history.
- **Docker SDK** communicates with the Docker Engine exposed by Docker Desktop.

## Prerequisites

This walkthrough is for a local Windows PowerShell development environment.

Install or prepare:

1. Windows 10/11 and Python compatible with the installed project dependencies.
2. [Git for Windows](https://git-scm.com/download/win).
3. [Docker Desktop](https://www.docker.com/products/docker-desktop/) and a running Docker Engine.
4. [Ollama for Windows](https://ollama.com/download).
5. [Temporal CLI](https://docs.temporal.io/cli).
6. The repository's Python dependencies.

No AWS credentials or Bedrock model activation are needed for this local Docker Monitor configuration.

## Run locally on Windows

### 1. Clone the repository and enter its folder

```powershell
git clone https://github.com/LondheShubham153/strands-temporal-agents.git
cd strands-temporal-agents
```

If you are using an existing clone, just open that repository folder in VS Code and continue.

### 2. Create and activate a Python virtual environment

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell blocks script activation in the current terminal, run:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.\.venv\Scripts\Activate.ps1
```

If this repository already uses a virtual environment in a parent folder, activate that environment instead of creating a second one.

### 3. Install Python dependencies

From the repository root:

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install "strands-agents[ollama]" temporalio docker
```

The final command ensures the local Ollama integration, Temporal SDK, and Docker SDK are available in the active environment. If the repository pins compatible versions in its requirements file, keep those pins consistent rather than upgrading individual packages arbitrarily.

### 4. Download the local model

Make sure Ollama is installed, then run:

```powershell
ollama pull qwen3.5:4b
ollama list
```

The model list should include `qwen3.5:4b`.

On Windows, the Ollama application normally runs the API server in the background. Check it with:

```powershell
Invoke-RestMethod http://localhost:11434/api/tags
```

If the Ollama API is not responding, open the Ollama application. Alternatively, start the server in a separate terminal:

```powershell
ollama serve
```

If `ollama serve` reports that port `11434` is already in use, an Ollama server may already be running; test the API endpoint rather than launching another server process.

### 5. Configure environment variables (optional)

The defaults are:

- `OLLAMA_HOST=http://localhost:11434`
- `OLLAMA_MODEL=qwen3.5:4b`
- `TEMPORAL_HOST=localhost:7233`
- `DOCKER_MONITOR_TASK_QUEUE=docker-monitor-queue`

To override these values in a PowerShell terminal, set the variables before launching the worker:

```powershell
$env:OLLAMA_HOST = "http://localhost:11434"
$env:OLLAMA_MODEL = "qwen3.5:4b"
$env:TEMPORAL_HOST = "localhost:7233"
$env:DOCKER_MONITOR_TASK_QUEUE = "docker-monitor-queue"
```

Environment variables set in one PowerShell window do not automatically appear in other windows. Set overrides in each terminal where they are needed, or use the documented defaults.

### 6. Start Docker Desktop and the demo containers

Open Docker Desktop and wait until the Engine is running. In a PowerShell terminal, from the repository root:

```powershell
cd .\docker_monitor
docker compose -f docker-compose.demo.yml up -d
docker ps
```

The `docker ps` command should show the demo containers that were started by the Compose file. If the Compose file uses a different set of services in your checkout, follow the services actually defined in that file.

### 7. Start the Temporal development server

Open a **separate PowerShell terminal**. Start the local Temporal development server:

```powershell
temporal server start-dev
```

Keep this terminal open. The local Temporal UI is normally available at:

[http://localhost:8233](http://localhost:8233)

The Temporal service listens on `localhost:7233` by default.

### 8. Start the Docker Monitor worker

Open another **separate PowerShell terminal**. From the repository root, activate the same Python environment and run:

```powershell
.\.venv\Scripts\Activate.ps1
python .\docker_monitor\docker_worker.py
```

If the virtual environment is outside the repository, activate its actual path instead. Keep the worker terminal running. The worker polls the `docker-monitor-queue` task queue and executes workflows and activities submitted by the client.

### 9. Start the Docker Monitor client

Open a fourth PowerShell terminal. From the repository root, activate the same environment and run:

```powershell
.\.venv\Scripts\Activate.ps1
python .\docker_monitor\docker_client.py
```

Enter a request at the client prompt. Keep the Temporal server, Ollama server, Docker Desktop, and worker running while testing.

## Example requests

Try requests individually:

```text
Check container status
Show running containers
Show stopped containers
Is demo-nginx healthy?
Show logs for demo-logger
Analyze logs from demo-logger
Restart demo-redis
Check demo-nginx health and restart it only if unhealthy
```

A restart request changes the state of a real container. Use it only when you intend to restart that container.

## Important behavior and limitations

- **Local model:** The Docker Monitor planner uses the configured Ollama model. It does not call Bedrock for this local path.
- **Local resources:** Inference uses the computer's CPU/GPU/RAM. Model performance depends on available hardware.
- **Docker permissions:** The process has the Docker permissions of the local user. Docker access can control containers and may grant broad control over the host; only run code you trust.
- **Health checks:** A container that is running but has no Docker `HEALTHCHECK` is reported as `unknown`, not automatically healthy. Conditional restart should occur only when the health activity explicitly reports `unhealthy`.
- **Log analysis:** The included log-analysis activity is keyword/rule based. It counts and surfaces common warning/error terms; it is not a complete AI root-cause analysis.
- **Monitoring model:** The worker polls for Temporal tasks. It does not, by itself, create an always-on periodic monitoring schedule. Periodic monitoring requires a schedule or recurring workflow to be configured separately.
- **Development environment:** `temporal server start-dev` is for local development and testing, not a production Temporal deployment.
- **No cloud deployment:** This walkthrough operates against the Docker Engine available on the local machine. It does not deploy to a remote Docker host or Kubernetes cluster.

## Troubleshooting

### `ollama` is not recognized

Install Ollama for Windows, reopen PowerShell/VS Code so PATH refreshes, and run:

```powershell
ollama --version
```

### Ollama API connection fails

Check:

```powershell
Invoke-RestMethod http://localhost:11434/api/tags
```

Open the Ollama application or start `ollama serve` in a separate terminal if no server is running.

### `temporal` is not recognized

Install the Temporal CLI for Windows using the [official Temporal CLI installation guide](https://docs.temporal.io/cli). Reopen PowerShell and verify:

```powershell
temporal --version
```

### Docker daemon connection fails

Open Docker Desktop, wait for the Engine to become ready, and verify:

```powershell
docker version
docker ps
```

### Worker starts but client cannot find a worker

Confirm that the Temporal server, worker, and client use the same Temporal address and task queue. The Docker Monitor default queue is `docker-monitor-queue`.

### The model returns a malformed plan or planning fails

Confirm the model is installed and reachable:

```powershell
ollama list
Invoke-RestMethod http://localhost:11434/api/tags
```

Then run a simple request first, such as `Check container status`, and inspect the worker terminal for the planning error.

## Files added or changed in this local adaptation

```text
strands-temporal-agents/
├── README.md                         # Original upstream README; left unchanged
├── README_OLLAMA_TEMPORAL.md         # This local-run guide
├── config.py                         # Local Ollama and Temporal configuration
└── docker_monitor/
    ├── docker_client.py              # Existing client entry point
    ├── docker_temporal_agent.py      # Ollama planner, workflow, and activities
    ├── docker_utils.py               # Docker SDK operations and health handling
    └── docker_worker.py              # Temporal worker entry point
```

## Acknowledgement

This work is an adaptation of the Docker Monitor example from [`LondheShubham153/strands-temporal-agents`](https://github.com/LondheShubham153/strands-temporal-agents). Retain the upstream project's license and attribution notices when redistributing or publishing modified code. Review the repository's license before sharing a fork or derivative.

## License and attribution

This document describes local changes only. It does not replace or override the license of the original repository. Check the upstream repository's `LICENSE` file and comply with its terms before publishing modifications.
