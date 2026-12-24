# monorepo-impact-cli

[![CI](https://github.com/fegadetejal99/monorepo-impact-cli/actions/workflows/ci.yml/badge.svg)](https://github.com/fegadetejal99/monorepo-impact-cli/actions/workflows/ci.yml)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

An impact-aware `git diff` analyzer and release-notes generator for microservices monorepos.

It reads a `git diff` across your repository, groups changed files by service, extracts changed **API routes**, **config/env keys**, and **event/Redis channels**, builds a lightweight cross-service dependency graph, and reports:

- **Directly changed services** with categorized contract/config diffs
- **Potentially impacted downstream services & UIs** (e.g. `gateway-service`, `worker-service`, `notification-service`, `platform-ui`) with explicit *why* reasons
- **Markdown release notes** grouped by service and change category (`API`, `Events`, `Config`, `Code`, `Docs`)
- **Optional breaking-change gating** (`--fail-on-breaking`) for CI pipelines

Only runtime dependency: `PyYAML>=6.0`.

## Install

```bash
pipx install git+https://github.com/fegadetejal99/monorepo-impact-cli.git
```

Or with `pip`:

```bash
pip install git+https://github.com/fegadetejal99/monorepo-impact-cli.git
```

For local development:

```bash
git clone https://github.com/fegadetejal99/monorepo-impact-cli.git
cd monorepo-impact-cli
pip install -e ".[dev]"
pytest -v tests
```

## Usage

### Analyze a diff

```bash
# Working tree vs HEAD
monorepo-impact-cli analyze .

# Between two git refs
monorepo-impact-cli analyze /path/to/monorepo --base main --head HEAD

# Output as JSON or Markdown
monorepo-impact-cli analyze . --base HEAD~1 --head HEAD --format json
monorepo-impact-cli analyze . --base HEAD~1 --head HEAD --format markdown

# Generate Markdown release notes
monorepo-impact-cli analyze . --base HEAD~1 --head HEAD --release-notes

# Fail CI if any API route, event channel, or config/env key is removed
monorepo-impact-cli analyze . --base origin/main --head HEAD --fail-on-breaking
```

### Print the detected dependency graph

```bash
monorepo-impact-cli map /path/to/monorepo
monorepo-impact-cli map /path/to/monorepo --format json
```

## What It Detects

| Signal | Supported Sources |
| --- | --- |
| **API Routes** | FastAPI / APIRouter (`@app.<method>`, `@router.<method>`), Spring Web (`@RequestMapping`, `@GetMapping`, `@PostMapping`, `@PutMapping`, `@DeleteMapping`, `@PatchMapping`) |
| **Config / Env Keys** | `application.yml`, `docker-compose.yml`, `.env`, `.properties`, `${ENV_VAR:default}`, `os.getenv(...)`, `process.env.*`, Spring Cloud `config-repo/<service>.yml` |
| **Event / Redis Channels** | Redis `publish`/`subscribe`/`psubscribe`, `*_CHANNEL` / `*_TOPIC` constants, YAML `*-channel` keys, STOMP `/topic/*` destinations |
| **Dependencies** | `docker-compose.yml` `depends_on` & URLs, Spring Cloud Gateway `Path=/api/**` predicates, outbound `/api/...` route calls, shared event channels, `config-repo/<service>.yml` |

## Real Sample Output

Generated directly against [`microservices-platform`](https://github.com/fegadetejal99/microservices-platform) (full outputs in [`examples/`](examples/)):

### `monorepo-impact-cli analyze ../microservices-platform --base 6ed8e29~1 --head 6ed8e29`

```text
Monorepo Impact Analysis: microservices-platform
Diff: 6ed8e29~1..6ed8e29
Summary: 7 file(s), 1 changed service(s), 4 impacted downstream, 0 breaking change(s)

Directly Changed Services:
  - task-service (7 file(s))
      [API] Added GET /api/tasks (task-service/app/main.py)
      [API] Added GET /api/tasks/health (task-service/app/main.py)
      [API] Added GET /api/tasks/{task_id} (task-service/app/main.py)
      [API] Added GET /metrics (task-service/app/main.py)
      [API] Added PATCH /api/tasks/{task_id}/status (task-service/app/main.py)
      [API] Added POST /api/tasks (task-service/app/main.py)
      [Event] Added task.created (task-service/app/events.py)
      [Event] Added task.created (task-service/app/main.py)
      [Config] Added DATABASE_URL (task-service/app/database.py)
      [Config] Added REDIS_ENABLED (task-service/app/events.py)
      [Config] Added REDIS_URL (task-service/app/events.py)
      [Config] Added TASK_CREATED_CHANNEL (task-service/app/events.py)
      [Code] task-service/app/__init__.py
      [Code] task-service/requirements.txt
      [Docs] task-service/README.md

Potentially Impacted Downstream Services:
  - gateway-service (direct)
      why: task-service: 6 API change(s), 2 event change(s), 4 config change(s) (URL reference to 'task-service' in gateway-service/src/main/resources/application.yml)
      why: task-service: 6 API change(s), 2 event change(s), 4 config change(s) (depends_on 'task-service' in docker-compose.yml)
      why: task-service: 6 API change(s), 2 event change(s), 4 config change(s) (env TASK_SERVICE_URL points to task-service)
      why: task-service: added route 'GET /api/tasks' (calls/routes '/api/tasks')
      why: task-service: added route 'GET /api/tasks/health' (calls/routes '/api/tasks')
      why: task-service: added route 'GET /api/tasks/{task_id}' (calls/routes '/api/tasks')
      why: task-service: added route 'PATCH /api/tasks/{task_id}/status' (calls/routes '/api/tasks')
      why: task-service: added route 'POST /api/tasks' (calls/routes '/api/tasks')
      why: task-service: added route 'GET /api/tasks/health' (calls/routes '/api/tasks/health')
      why: task-service: 6 API change(s), 2 event change(s), 4 config change(s) (env 'TASK_SERVICE_URL')
  - platform-ui (direct)
      why: task-service: added route 'GET /api/tasks' (calls/routes '/api/tasks')
      why: task-service: added route 'GET /api/tasks/health' (calls/routes '/api/tasks')
      why: task-service: added route 'GET /api/tasks/{task_id}' (calls/routes '/api/tasks')
      why: task-service: added route 'PATCH /api/tasks/{task_id}/status' (calls/routes '/api/tasks')
      why: task-service: added route 'POST /api/tasks' (calls/routes '/api/tasks')
      why: task-service: added route 'GET /api/tasks/health' (calls/routes '/api/tasks/health')
      why: downstream of task-service -> gateway-service (depends_on 'gateway-service' in docker-compose.yml)
  - worker-service (direct)
      why: task-service: 6 API change(s), 2 event change(s), 4 config change(s) (depends_on 'task-service' in docker-compose.yml)
      why: task-service: 6 API change(s), 2 event change(s), 4 config change(s) (env TASK_SERVICE_URL points to task-service)
      why: task-service: added route 'PATCH /api/tasks/{task_id}/status' (calls/routes '/api/tasks/{param}/status')
      why: task-service: added event channel 'task.created' (subscribes to event channel 'task.created')
      why: task-service: 6 API change(s), 2 event change(s), 4 config change(s) (env 'TASK_SERVICE_URL')
  - notification-service (hop 2)
      why: downstream of task-service -> worker-service (subscribes to event channel 'task.status.changed' published by worker-service)
```

### `monorepo-impact-cli analyze ../microservices-platform --base 27f556a~1 --head 27f556a --release-notes`

```markdown
# Release Notes: `microservices-platform` (`27f556a~1..27f556a`)

## Changes by Service

#### `websocket-service` (5 file(s))

- **Events**
  - Added `/topic/tasks` (websocket-service/src/main/java/com/tejalf/websocket/listener/TaskStatusEventListener.java)
  - Added `task.status.changed` (websocket-service/src/main/resources/application.yml)
- **Config**
  - Added `CONFIG_SERVER_URL` (websocket-service/src/main/resources/application.yml)
  - Added `REDIS_ENABLED` (websocket-service/src/main/resources/application.yml)
  - Added `REDIS_HOST` (websocket-service/src/main/resources/application.yml)
  - Added `REDIS_PORT` (websocket-service/src/main/resources/application.yml)
  - Added `SERVER_PORT` (websocket-service/src/main/resources/application.yml)
  - Added `TASK_STATUS_CHANNEL` (websocket-service/src/main/resources/application.yml)
  - Added `management.endpoint.health.show-details` (websocket-service/src/main/resources/application.yml)
  - Added `management.endpoints.web.exposure.include` (websocket-service/src/main/resources/application.yml)
  - Added `redis.enabled` (websocket-service/src/main/resources/application.yml)
  - Added `redis.task-status-channel` (websocket-service/src/main/resources/application.yml)
  - Added `spring.config.import` (websocket-service/src/main/resources/application.yml)
  - Added `spring.data.redis.host` (websocket-service/src/main/resources/application.yml)
  - Added `spring.data.redis.port` (websocket-service/src/main/resources/application.yml)
  - Modified `server.port` (`9999` -> `${SERVER_PORT:9999}`) (websocket-service/src/main/resources/application.yml)
- **Code**
  - `websocket-service/src/main/java/com/tejalf/websocket/config/RedisTaskEventConfig.java`
- **Docs**
  - `websocket-service/README.md`

## Potentially Impacted Downstream Services

- **`config-service`** (direct)
  - websocket-service: added event channel 'task.status.changed' (referenced by config-service)
- **`gateway-service`** (direct)
  - websocket-service: 2 event change(s), 14 config change(s) (URL reference to 'websocket-service' in gateway-service/src/main/resources/application.yml)
  - websocket-service: 2 event change(s), 14 config change(s) (depends_on 'websocket-service' in docker-compose.yml)
  - websocket-service: 2 event change(s), 14 config change(s) (env WEBSOCKET_SERVICE_URL points to websocket-service)
  - websocket-service: 2 event change(s), 14 config change(s) (calls/routes '/api/websocket')
- **`notification-service`** (direct)
  - websocket-service: added event channel 'task.status.changed' (referenced by notification-service)
- **`platform-ui`** (direct)
  - websocket-service: added event channel '/topic/tasks' (event channel '/topic/tasks')
  - downstream of websocket-service -> gateway-service (depends_on 'gateway-service' in docker-compose.yml)
- **`worker-service`** (direct)
  - websocket-service: added event channel 'task.status.changed' (referenced by worker-service)
```

## Exit Codes

| Code | Meaning |
| --- | --- |
| `0` | Success (or no breaking changes when `--fail-on-breaking` is set) |
| `1` | Breaking changes detected (removed API route, event channel, or config/env key) with `--fail-on-breaking` |
| `2` | Invalid arguments, missing repository, invalid git ref, or git execution error |

## License

MIT — see [LICENSE](LICENSE).
