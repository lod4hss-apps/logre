"""Persistent, endpoint-scoped SPARQL queries, stored beside Logre's config file."""

import os
import re
import tempfile
from pathlib import Path
from threading import RLock

from yaml import safe_dump, safe_load


_lock = RLock()
_declared_prefix = re.compile(r"(?im)^\s*PREFIX\s+([A-Za-z][\w.-]*)\s*:")
_used_prefix = re.compile(r"(?<![\w:/])([A-Za-z][\w.-]*):(?=[\w-])")


def freeze_query_prefixes(text: str, prefixes) -> str:
    """Embed used implicit prefixes so a saved query does not depend on a bundle."""
    declared = set(_declared_prefix.findall(text))
    used = set(_used_prefix.findall(text))
    lines = [prefix.to_sparql() for prefix in prefixes or []
             if prefix.short in used and prefix.short not in declared]
    return "\n".join([*lines, text])


def query_store_path(config_path: Path) -> Path:
    return config_path.with_name("sparql-queries.yaml")


def _read(path: Path) -> dict:
    if not path.exists():
        return {}
    content = safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(content, dict):
        raise ValueError(f"Invalid SPARQL query store: {path}")
    if not isinstance(content.get("endpoints", {}), dict):
        raise ValueError(f"Invalid endpoints in SPARQL query store: {path}")
    return content


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=".sparql-queries-",
            suffix=".tmp", delete=False,
        ) as file:
            temporary = Path(file.name)
            safe_dump(data, file, sort_keys=False, allow_unicode=True)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def get_endpoint_queries(config_path: Path, endpoint_key: str) -> list[list[str]]:
    if not endpoint_key:
        return []
    with _lock:
        data = _read(query_store_path(config_path))
        queries = data.get("endpoints", {}).get(endpoint_key, {})
        if not isinstance(queries, dict):
            raise ValueError(f"Invalid saved queries for endpoint {endpoint_key}")
        return [[name, text] for name, text in queries.items()
                if isinstance(name, str) and isinstance(text, str)]


def save_endpoint_query(config_path: Path, endpoint_key: str, name: str, text: str) -> None:
    if not endpoint_key or not name.strip() or not text.strip():
        raise ValueError("An endpoint, query name and query text are required")
    with _lock:
        path = query_store_path(config_path)
        data = _read(path)
        data.setdefault("endpoints", {}).setdefault(endpoint_key, {})[name.strip()] = text
        _write(path, data)


def delete_endpoint_query(config_path: Path, endpoint_key: str, name: str) -> None:
    with _lock:
        path = query_store_path(config_path)
        data = _read(path)
        queries = data.get("endpoints", {}).get(endpoint_key, {})
        if name in queries:
            del queries[name]
            _write(path, data)


def delete_endpoint_queries(config_path: Path, endpoint_key: str) -> None:
    with _lock:
        path = query_store_path(config_path)
        data = _read(path)
        if endpoint_key in data.get("endpoints", {}):
            del data["endpoints"][endpoint_key]
            _write(path, data)


def rename_endpoint_queries(config_path: Path, old_key: str, new_key: str) -> None:
    if not old_key or not new_key or old_key == new_key:
        return
    with _lock:
        path = query_store_path(config_path)
        data = _read(path)
        endpoints = data.get("endpoints", {})
        if old_key not in endpoints:
            return
        if new_key in endpoints:
            raise ValueError(f"Saved queries already exist for endpoint {new_key}")
        endpoints[new_key] = endpoints.pop(old_key)
        _write(path, data)
