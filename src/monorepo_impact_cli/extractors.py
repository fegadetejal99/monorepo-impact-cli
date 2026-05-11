"""Extract API routes, config/env keys, and event/Redis channels from source files."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import yaml

from monorepo_impact_cli.models import ApiRoute, ConfigKey, EventChannel

# --- FastAPI / Starlette / APIRouter ---
_FASTAPI_DECORATOR_RE = re.compile(
    r"""@\s*(?:app|router|api_router)\s*\.\s*(get|post|put|delete|patch|options|head)\s*\(\s*["']([^"']+)["']""",
    re.IGNORECASE,
)

# --- Spring Web annotations ---
_SPRING_CLASS_MAPPING_RE = re.compile(
    r"""@RequestMapping\s*\(([^)]*)\)\s*(?:public\s+)?(?:class|interface)\b""",
    re.DOTALL,
)
_SPRING_METHOD_MAPPING_RE = re.compile(
    r"""@(Get|Post|Put|Delete|Patch|Request)Mapping(?:\s*\(([^)]*)\))?""",
    re.DOTALL,
)
_QUOTED_PATH_RE = re.compile(r"""["'](/[^"']*)["']""")
_VALUE_OR_PATH_ARG_RE = re.compile(r"""(?:value|path)\s*=\s*(?:\{\s*)?["']([^"']*)["']""")
_SPRING_METHOD_ARG_RE = re.compile(r"""RequestMethod\.(GET|POST|PUT|DELETE|PATCH|OPTIONS|HEAD)""")

# --- Gateway route predicates ---
_GATEWAY_PATH_PREDICATE_RE = re.compile(r"""Path\s*=\s*([^\s,]+)""")

# --- Env & YAML placeholders ---
_ENV_PLACEHOLDER_RE = re.compile(r"""\$\{([A-Z][A-Z0-9_]*)(?::([^}]*))?\}""")
_PY_GETENV_RE = re.compile(
    r"""os\.(?:getenv|environ\.get)\(\s*["']([A-Z][A-Z0-9_]*)["'](?:\s*,\s*["']([^"']*)["'])?\s*\)"""
)
_PY_ENVIRON_IDX_RE = re.compile(r"""os\.environ\[\s*["']([A-Z][A-Z0-9_]*)["']\s*\]""")
_JS_PROCESS_ENV_RE = re.compile(r"""process\.env\.([A-Z][A-Z0-9_]*)""")
_DOTENV_LINE_RE = re.compile(r"""^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$""")

# --- Event / Redis channel patterns ---
_EVENT_VAR_RE = re.compile(
    r"""([A-Z][A-Z0-9_]*(?:CHANNEL|TOPIC|QUEUE|STREAM))\s*=\s*(?:os\.(?:getenv|environ\.get)\([^,]+,\s*)?["']([a-zA-Z0-9_./:-]+)["']"""
)
_EVENT_CALL_RE = re.compile(
    r"""\b(publish|subscribe|psubscribe)\s*\(\s*([A-Za-z_][A-Za-z0-9_]*|["'][^"']+["'])""",
)
_JAVA_EVENT_PROP_RE = re.compile(
    r"""@Value\s*\(\s*["']\$\{([A-Z][A-Z0-9_]*(?:CHANNEL|TOPIC|QUEUE|STREAM))(?::([^}"']+))?\}["']\s*\)"""
)
_JAVA_TOPIC_CONST_RE = re.compile(
    r"""(?:CHANNEL|TOPIC|QUEUE|STREAM)\s*=\s*["']([^"']+)["']"""
)
_STOMP_TOPIC_RE = re.compile(r"""["'](/topic/[a-zA-Z0-9_./-]+)["']""")
_DOTTED_CHANNEL_VALUE_RE = re.compile(r"""^[a-z][a-z0-9_-]*(?:\.[a-z0-9_-]+)+$""")
_CHANNEL_YAML_KEY_RE = re.compile(r"""(?:^|[._-])(channel|topic|queue|stream|event)s?$""", re.IGNORECASE)
_CODE_EVENT_REF_RE = re.compile(
    r"""["']((?:task|order|user|payment|job|event|notification|audit)\.[a-z0-9_-]+(?:\.[a-z0-9_-]+)*)["']"""
)

# --- Outbound route references ---
_ROUTE_REF_RE = re.compile(r"""(/api/[a-zA-Z0-9_{}-]+(?:/[a-zA-Z0-9_{}-]+)*)""")


def _join_paths(base: str, sub: str) -> str:
    base_clean = base.strip()
    sub_clean = sub.strip()
    if not base_clean and not sub_clean:
        return "/"
    if not base_clean:
        return sub_clean if sub_clean.startswith("/") else f"/{sub_clean}"
    if not sub_clean:
        return base_clean if base_clean.startswith("/") else f"/{base_clean}"
    joined = f"{base_clean.rstrip('/')}/{sub_clean.lstrip('/')}"
    return joined if joined.startswith("/") else f"/{joined}"


def normalize_route_path(path: str) -> str:
    """Normalize a route path for cross-service matching."""
    cleaned = path.strip().split("?", 1)[0]
    cleaned = re.sub(r"\$\{[^}]+\}", "{param}", cleaned)
    cleaned = re.sub(r"\{[^}]+\}", "{param}", cleaned)
    cleaned = re.sub(r"/\*\*$", "", cleaned)
    if len(cleaned) > 1:
        cleaned = cleaned.rstrip("/")
    return cleaned or "/"


def _is_yaml_file(rel_path: str) -> bool:
    lower = rel_path.lower()
    return lower.endswith((".yml", ".yaml"))


def _is_dotenv_file(rel_path: str) -> bool:
    name = Path(rel_path).name.lower()
    return name == ".env" or name.startswith(".env.") or name.endswith(".env")


def _is_compose_file(rel_path: str) -> bool:
    name = Path(rel_path).name.lower()
    return name in (
        "docker-compose.yml",
        "docker-compose.yaml",
        "compose.yml",
        "compose.yaml",
    )


def _is_doc_file(rel_path: str) -> bool:
    lower = rel_path.lower()
    return (
        lower.endswith((".md", ".mdx", ".rst", ".txt"))
        and Path(lower).name != "requirements.txt"
    ) or lower.startswith("docs/")


def is_config_file(rel_path: str) -> bool:
    lower = rel_path.lower()
    return (
        _is_yaml_file(lower)
        or _is_dotenv_file(lower)
        or lower.endswith((".properties", ".toml", ".ini", ".cfg"))
        or Path(lower).name in ("dockerfile", "package.json", "pom.xml")
    )


def is_doc_file(rel_path: str) -> bool:
    return _is_doc_file(rel_path)


def extract_api_routes(rel_path: str, content: str) -> List[ApiRoute]:
    """Extract FastAPI and Spring HTTP routes from a file."""
    lower = rel_path.lower()
    routes: List[ApiRoute] = []
    seen: Set[Tuple[str, str]] = set()

    if lower.endswith(".py"):
        for match in _FASTAPI_DECORATOR_RE.finditer(content):
            method = match.group(1).upper()
            path = match.group(2).strip()
            key = (method, path)
            if key not in seen:
                seen.add(key)
                routes.append(ApiRoute(method=method, path=path, file=rel_path, framework="fastapi"))

    elif lower.endswith((".java", ".kt")):
        class_base = ""
        class_match = _SPRING_CLASS_MAPPING_RE.search(content)
        if class_match:
            args = class_match.group(1)
            val_match = _VALUE_OR_PATH_ARG_RE.search(args) or _QUOTED_PATH_RE.search(args)
            if val_match:
                class_base = val_match.group(1)
            # Only search methods after class declaration start to avoid re-matching class annotation
            search_text = content[class_match.end():]
        else:
            search_text = content

        for match in _SPRING_METHOD_MAPPING_RE.finditer(search_text):
            kind = match.group(1).upper()
            args = match.group(2) or ""
            if kind == "REQUEST":
                method_match = _SPRING_METHOD_ARG_RE.search(args)
                method = method_match.group(1).upper() if method_match else "ANY"
            else:
                method = kind

            sub_path = ""
            if args.strip():
                val_match = _VALUE_OR_PATH_ARG_RE.search(args) or _QUOTED_PATH_RE.search(args)
                if val_match:
                    sub_path = val_match.group(1)
                elif args.strip().startswith(('"', "'")):
                    simple = re.search(r"""["']([^"']*)["']""", args)
                    if simple:
                        sub_path = simple.group(1)

            full_path = _join_paths(class_base, sub_path)
            key = (method, full_path)
            if key not in seen:
                seen.add(key)
                routes.append(ApiRoute(method=method, path=full_path, file=rel_path, framework="spring"))

    return routes


def extract_gateway_route_refs(content: str) -> Set[str]:
    """Extract Spring Cloud Gateway Path=/api/... predicates from YAML."""
    refs: Set[str] = set()
    for match in _GATEWAY_PATH_PREDICATE_RE.finditer(content):
        raw = match.group(1).strip().strip('"\'')
        if raw.startswith("/"):
            refs.add(normalize_route_path(raw))
    return refs


def extract_route_references(rel_path: str, content: str) -> Set[str]:
    """Extract outbound API path references (e.g. /api/tasks) from code or YAML."""
    refs: Set[str] = set()
    lower = rel_path.lower()
    if _is_yaml_file(lower):
        refs.update(extract_gateway_route_refs(content))
    if lower.endswith((".py", ".java", ".kt", ".ts", ".tsx", ".js", ".jsx", ".yml", ".yaml")):
        for match in _ROUTE_REF_RE.finditer(content):
            refs.add(normalize_route_path(match.group(1)))
    return refs


def _flatten_yaml(obj: Any, prefix: str = "") -> List[Tuple[str, str]]:
    items: List[Tuple[str, str]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            key_str = str(k)
            full_key = f"{prefix}.{key_str}" if prefix else key_str
            if isinstance(v, (dict, list)):
                items.extend(_flatten_yaml(v, full_key))
            elif v is None:
                items.append((full_key, ""))
            else:
                items.append((full_key, str(v)))
    elif isinstance(obj, list):
        for idx, v in enumerate(obj):
            if isinstance(v, dict):
                items.extend(_flatten_yaml(v, f"{prefix}[{idx}]"))
            elif isinstance(v, str) and prefix.lower().endswith(".environment") and "=" in v:
                env_k, env_v = v.split("=", 1)
                items.append((env_k.strip(), env_v.strip()))
    return items


def parse_yaml_safe(content: str) -> Any:
    try:
        return yaml.safe_load(content)
    except yaml.YAMLError:
        return None


def extract_config_keys(rel_path: str, content: str) -> List[ConfigKey]:
    """Extract config/env keys from YAML, docker-compose, .env, and source files."""
    lower = rel_path.lower()
    keys: Dict[str, ConfigKey] = {}

    if _is_dotenv_file(rel_path):
        for line in content.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            match = _DOTENV_LINE_RE.match(stripped)
            if match:
                key, value = match.group(1), match.group(2).strip().strip('"\'')
                keys[key] = ConfigKey(key=key, value=value, source="env", file=rel_path)
        return list(keys.values())

    if _is_yaml_file(rel_path):
        data = parse_yaml_safe(content)
        is_compose = _is_compose_file(rel_path)
        source_kind = "compose" if is_compose else "yaml"

        if isinstance(data, dict):
            if is_compose and isinstance(data.get("services"), dict):
                for svc_name, svc_cfg in data["services"].items():
                    if not isinstance(svc_cfg, dict):
                        continue
                    env = svc_cfg.get("environment")
                    if isinstance(env, dict):
                        for ek, ev in env.items():
                            key_name = f"{svc_name}.{ek}"
                            keys[key_name] = ConfigKey(
                                key=key_name,
                                value="" if ev is None else str(ev),
                                source="compose",
                                file=rel_path,
                            )
                    elif isinstance(env, list):
                        for entry in env:
                            if isinstance(entry, str) and "=" in entry:
                                ek, ev = entry.split("=", 1)
                                key_name = f"{svc_name}.{ek.strip()}"
                                keys[key_name] = ConfigKey(
                                    key=key_name,
                                    value=ev.strip(),
                                    source="compose",
                                    file=rel_path,
                                )
                    ports = svc_cfg.get("ports")
                    if isinstance(ports, list):
                        key_name = f"{svc_name}.ports"
                        keys[key_name] = ConfigKey(
                            key=key_name,
                            value=",".join(str(p) for p in ports),
                            source="compose",
                            file=rel_path,
                        )
            else:
                for flat_k, flat_v in _flatten_yaml(data):
                    keys[flat_k] = ConfigKey(
                        key=flat_k,
                        value=flat_v,
                        source=source_kind,
                        file=rel_path,
                    )

        # Also extract ${ENV_VAR:default} placeholders from YAML
        for match in _ENV_PLACEHOLDER_RE.finditer(content):
            env_k = match.group(1)
            default_v = match.group(2) if match.group(2) is not None else ""
            if env_k not in keys:
                keys[env_k] = ConfigKey(key=env_k, value=default_v, source="env", file=rel_path)
        return list(keys.values())

    if lower.endswith(".py"):
        for match in _PY_GETENV_RE.finditer(content):
            env_k, default_v = match.group(1), match.group(2)
            keys[env_k] = ConfigKey(key=env_k, value=default_v, source="env", file=rel_path)
        for match in _PY_ENVIRON_IDX_RE.finditer(content):
            env_k = match.group(1)
            keys.setdefault(env_k, ConfigKey(key=env_k, value=None, source="env", file=rel_path))

    elif lower.endswith((".java", ".kt")):
        for match in _ENV_PLACEHOLDER_RE.finditer(content):
            env_k = match.group(1)
            default_v = match.group(2)
            keys[env_k] = ConfigKey(key=env_k, value=default_v, source="env", file=rel_path)

    elif lower.endswith((".ts", ".tsx", ".js", ".jsx")):
        for match in _JS_PROCESS_ENV_RE.finditer(content):
            env_k = match.group(1)
            keys[env_k] = ConfigKey(key=env_k, value=None, source="env", file=rel_path)

    elif lower.endswith(".properties"):
        for line in content.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            k, v = stripped.split("=", 1)
            k = k.strip()
            if k:
                keys[k] = ConfigKey(key=k, value=v.strip(), source="properties", file=rel_path)

    return list(keys.values())


def extract_event_channels(rel_path: str, content: str) -> List[EventChannel]:
    """Extract Redis Pub/Sub channels, STOMP topics, and event channel names."""
    lower = rel_path.lower()
    channels: Dict[Tuple[str, str], EventChannel] = {}
    const_to_channel: Dict[str, str] = {}

    def _add(name: str, role: str) -> None:
        cleaned = name.strip().strip('"\'')
        if not cleaned or len(cleaned) < 3:
            return
        # Skip obvious env placeholders or URLs
        if cleaned.startswith(("http://", "https://", "redis://", "${")):
            return
        # Upgrade role precedence: publish/subscribe > config > reference
        existing_roles = {r for (n, r) in channels if n == cleaned}
        if role == "reference" and existing_roles:
            return
        if role == "config" and ({"publish", "subscribe"} & existing_roles):
            return
        channels[(cleaned, role)] = EventChannel(name=cleaned, role=role, file=rel_path)

    if _is_yaml_file(rel_path):
        data = parse_yaml_safe(content)
        if isinstance(data, dict):
            for flat_k, flat_v in _flatten_yaml(data):
                if _CHANNEL_YAML_KEY_RE.search(flat_k) and flat_v:
                    # Extract default from ${VAR:task.status.changed}
                    ph = _ENV_PLACEHOLDER_RE.search(flat_v)
                    if ph and ph.group(2):
                        _add(ph.group(2), "config")
                    elif _DOTTED_CHANNEL_VALUE_RE.match(flat_v.strip()) or flat_v.strip().startswith("/topic/"):
                        _add(flat_v.strip(), "config")
        return list(channels.values())

    if _is_dotenv_file(rel_path):
        for line in content.splitlines():
            match = _DOTENV_LINE_RE.match(line.strip())
            if match and any(tok in match.group(1).upper() for tok in ("CHANNEL", "TOPIC", "QUEUE", "STREAM")):
                val = match.group(2).strip().strip('"\'')
                if val:
                    _add(val, "config")
        return list(channels.values())

    if not lower.endswith((".py", ".java", ".kt", ".ts", ".tsx", ".js", ".jsx")):
        return []

    # 1. Constant assignments (e.g. TASK_CREATED_CHANNEL = os.getenv("...", "task.created"))
    for match in _EVENT_VAR_RE.finditer(content):
        const_name, channel_name = match.group(1), match.group(2)
        const_to_channel[const_name] = channel_name
        _add(channel_name, "config")

    for match in _JAVA_EVENT_PROP_RE.finditer(content):
        const_name, default_val = match.group(1), match.group(2)
        if default_val:
            const_to_channel[const_name] = default_val
            _add(default_val, "config")

    for match in _JAVA_TOPIC_CONST_RE.finditer(content):
        val = match.group(1).strip()
        if val.startswith("/topic/") or _DOTTED_CHANNEL_VALUE_RE.match(val):
            _add(val, "config")

    # 2. Direct publish / subscribe calls
    for match in _EVENT_CALL_RE.finditer(content):
        verb, arg = match.group(1), match.group(2)
        role = "publish" if verb == "publish" else "subscribe"
        if arg.startswith(('"', "'")):
            _add(arg, role)
        elif arg in const_to_channel:
            _add(const_to_channel[arg], role)

    # 3. STOMP topics
    for match in _STOMP_TOPIC_RE.finditer(content):
        _add(match.group(1), "reference")

    # 4. Well-known dotted domain event names referenced in string literals
    for match in _CODE_EVENT_REF_RE.finditer(content):
        _add(match.group(1), "reference")

    return list(channels.values())
