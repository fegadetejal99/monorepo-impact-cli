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
