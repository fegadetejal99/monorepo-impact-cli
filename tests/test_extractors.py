"""Unit tests for route, config/env, and event/Redis channel extractors."""

from __future__ import annotations

from monorepo_impact_cli.extractors import (
    extract_api_routes,
    extract_config_keys,
    extract_event_channels,
    extract_route_references,
    normalize_route_path,
)


def test_extract_fastapi_routes() -> None:
    src = '''
from fastapi import APIRouter, FastAPI
app = FastAPI()
router = APIRouter()

@app.get("/api/tasks/health", tags=["Health"])
def health():
    return {"ok": True}

@app.post("/api/tasks", status_code=201)
def create_task():
    return {}

@router.patch('/api/tasks/{task_id}/status')
def update_status(task_id: str):
    return {}
'''
    routes = extract_api_routes("task-service/app/main.py", src)
    assert [r.signature for r in routes] == [
        "GET /api/tasks/health",
        "POST /api/tasks",
        "PATCH /api/tasks/{task_id}/status",
    ]
    assert all(r.framework == "fastapi" for r in routes)


def test_extract_spring_routes_with_class_mapping() -> None:
    src = '''
@RestController
@RequestMapping("/api/auth")
public class AuthController {

    @PostMapping("/login")
    public ResponseEntity<?> login() { return null; }

    @GetMapping("/me")
    public ResponseEntity<?> me() { return null; }

    @GetMapping
    public ResponseEntity<?> root() { return null; }

    @RequestMapping(value = "/logout", method = RequestMethod.POST)
    public ResponseEntity<?> logout() { return null; }
}
'''
    routes = extract_api_routes("auth-service/AuthController.java", src)
    assert [r.signature for r in routes] == [
        "POST /api/auth/login",
        "GET /api/auth/me",
        "GET /api/auth",
        "POST /api/auth/logout",
    ]
    assert all(r.framework == "spring" for r in routes)


def test_extract_config_keys_yaml_dotenv_and_compose() -> None:
    yml = '''
gateway:
  rate-limit:
    max-requests: 60
    window-seconds: 60
redis:
  channel: ${TASK_STATUS_CHANNEL:task.status.changed}
'''
    yml_keys = {k.key: k.value for k in extract_config_keys("config-service/config-repo/gateway-service.yml", yml)}
    assert yml_keys["gateway.rate-limit.max-requests"] == "60"
    assert yml_keys["gateway.rate-limit.window-seconds"] == "60"
    assert yml_keys["TASK_STATUS_CHANNEL"] == "task.status.changed"

    env_text = '''
# comment
export API_PORT=8080
JWT_SECRET="super-secret"
REDIS_URL=redis://localhost:6379/0
'''
    env_keys = {k.key: k.value for k in extract_config_keys("task-service/.env", env_text)}
    assert env_keys == {
        "API_PORT": "8080",
        "JWT_SECRET": "super-secret",
        "REDIS_URL": "redis://localhost:6379/0",
    }

    compose_text = '''
services:
  worker-service:
    environment:
      REDIS_URL: redis://redis:6379/0
      WORK_DELAY_SECONDS: "2.0"
    ports:
      - "8090:8090"
'''
    compose_keys = {k.key: k.value for k in extract_config_keys("docker-compose.yml", compose_text)}
    assert compose_keys["worker-service.REDIS_URL"] == "redis://redis:6379/0"
    assert compose_keys["worker-service.WORK_DELAY_SECONDS"] == "2.0"
    assert compose_keys["worker-service.ports"] == "8090:8090"


def test_extract_event_channels() -> None:
    py_src = '''
TASK_CREATED_CHANNEL = os.getenv("TASK_CREATED_CHANNEL", "task.created")
TASK_STATUS_CHANNEL = os.getenv("TASK_STATUS_CHANNEL", "task.status.changed")

def run(client, pubsub):
    pubsub.subscribe(TASK_CREATED_CHANNEL)
    client.publish(TASK_STATUS_CHANNEL, "{}")
'''
    events = {(e.name, e.role) for e in extract_event_channels("worker-service/worker.py", py_src)}
    assert ("task.created", "subscribe") in events
    assert ("task.status.changed", "publish") in events

    yml_src = '''
app:
  task-status-channel: ${TASK_STATUS_CHANNEL:task.status.changed}
'''
    yml_events = {(e.name, e.role) for e in extract_event_channels("websocket-service/application.yml", yml_src)}
    assert ("task.status.changed", "config") in yml_events

    java_src = '''
private static final String TASKS_TOPIC = "/topic/tasks";
'''
    java_events = {e.name for e in extract_event_channels("websocket-service/Listener.java", java_src)}
    assert "/topic/tasks" in java_events


def test_extract_route_references_and_normalize() -> None:
    gw_yml = '''
spring:
  cloud:
    gateway:
      routes:
        - id: tasks
          uri: http://task-service:8000
          predicates:
            - Path=/api/tasks/**
'''
    refs = extract_route_references("gateway-service/application.yml", gw_yml)
    assert "/api/tasks" in refs
    assert normalize_route_path("/api/tasks/{task_id}/status") == "/api/tasks/{param}/status"
