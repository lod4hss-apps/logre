"""Small, persistent histories of entity writes and visits."""

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock

from lib.config_paths import get_config_path


MAX_EVENTS = 200
MAX_VIEWS_PER_CONTEXT = 5
_lock = RLock()


def activity_path() -> Path:
    return get_config_path().with_name("entity-activity.json")


def viewed_path() -> Path:
    return get_config_path().with_name("entity-views.json")


def _load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    events = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(events, list):
        raise ValueError("Invalid entity activity history")
    return [event for event in events if isinstance(event, dict)]


def _write(path: Path, events: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent,
            prefix=".entity-activity-", suffix=".tmp", delete=False,
        ) as file:
            temporary = Path(file.name)
            json.dump(events, file, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def record_entity_write(
    endpoint_key: str, bundle_key: str, graph_uri: str | None,
    uri: str, label: str, action: str,
) -> None:
    """Record only successful creations/edits; keep the latest event per entity."""
    if action not in ("created", "modified"):
        raise ValueError(f"Unsupported entity activity: {action}")
    if not endpoint_key or not bundle_key or not uri:
        return
    graph = graph_uri or ""
    with _lock:
        path = activity_path()
        events = [
            event for event in _load(path)
            if not (
                event.get("endpoint") == endpoint_key
                and event.get("bundle") == bundle_key
                and event.get("graph") == graph
                and event.get("uri") == uri
            )
        ]
        events.append({
            "endpoint": endpoint_key, "bundle": bundle_key, "graph": graph,
            "uri": uri, "label": label or uri, "action": action,
            "at": datetime.now(timezone.utc).isoformat(),
        })
        _write(path, events[-MAX_EVENTS:])


def get_recent_writes(
    endpoint_key: str, bundle_key: str, graph_uri: str | None, limit: int = 5
) -> list[dict]:
    if not endpoint_key or not bundle_key:
        return []
    with _lock:
        events = _load(activity_path())
    return [
        event for event in reversed(events)
        if event.get("endpoint") == endpoint_key
        and event.get("bundle") == bundle_key
        and event.get("graph") == (graph_uri or "")
        and event.get("uri")
    ][:limit]


def remember_viewed_entity(
    endpoint_key: str, bundle_key: str, graph_uri: str | None,
    uri: str, label: str,
) -> None:
    """Remember the last five cards viewed in this bundle across sessions."""
    if not endpoint_key or not bundle_key or not uri:
        return
    graph = graph_uri or ""
    with _lock:
        path = viewed_path()
        entries = _load(path)
        if entries and all(
            entries[-1].get(field) == value
            for field, value in (
                ("endpoint", endpoint_key), ("bundle", bundle_key),
                ("graph", graph), ("uri", uri), ("label", label or uri),
            )
        ):
            return
        context = [
            entry for entry in entries
            if entry.get("endpoint") == endpoint_key
            and entry.get("bundle") == bundle_key
            and entry.get("graph") == graph
            and entry.get("uri") != uri
        ]
        context.append({
            "endpoint": endpoint_key, "bundle": bundle_key, "graph": graph,
            "uri": uri, "label": label or uri,
        })
        other = [
            entry for entry in entries
            if not (
                entry.get("endpoint") == endpoint_key
                and entry.get("bundle") == bundle_key
                and entry.get("graph") == graph
            )
        ]
        _write(path, (other + context[-MAX_VIEWS_PER_CONTEXT:])[-MAX_EVENTS:])


def get_recent_views(
    endpoint_key: str, bundle_key: str, graph_uri: str | None, limit: int = 5
) -> list[dict]:
    if not endpoint_key or not bundle_key:
        return []
    with _lock:
        entries = _load(viewed_path())
    return [
        entry for entry in reversed(entries)
        if entry.get("endpoint") == endpoint_key
        and entry.get("bundle") == bundle_key
        and entry.get("graph") == (graph_uri or "")
        and entry.get("uri")
    ][:limit]


def forget_viewed_entity(
    endpoint_key: str, bundle_key: str, graph_uri: str | None, uri: str
) -> None:
    with _lock:
        path = viewed_path()
        if not path.exists():
            return
        entries = [
            entry for entry in _load(path)
            if not (
                entry.get("endpoint") == endpoint_key
                and entry.get("bundle") == bundle_key
                and entry.get("graph") == (graph_uri or "")
                and entry.get("uri") == uri
            )
        ]
        _write(path, entries)


def refresh_entity_label(
    endpoint_key: str, bundle_key: str, graph_uri: str | None,
    uri: str, label: str,
) -> None:
    """Improve an existing activity label without recording a new modification."""
    if not label or label == uri:
        return
    with _lock:
        path = activity_path()
        if not path.exists():
            return
        events = _load(path)
        changed = False
        for event in events:
            if (
                event.get("endpoint") == endpoint_key
                and event.get("bundle") == bundle_key
                and event.get("graph") == (graph_uri or "")
                and event.get("uri") == uri
                and event.get("label") != label
            ):
                event["label"] = label
                changed = True
        if changed:
            _write(path, events)


def forget_entity(
    endpoint_key: str, bundle_key: str, graph_uri: str | None, uri: str
) -> None:
    """Remove a deleted entity from both persistent histories."""
    with _lock:
        path = activity_path()
        if path.exists():
            events = [
                event for event in _load(path)
                if not (
                    event.get("endpoint") == endpoint_key
                    and event.get("bundle") == bundle_key
                    and event.get("graph") == (graph_uri or "")
                    and event.get("uri") == uri
                )
            ]
            _write(path, events)
        forget_viewed_entity(endpoint_key, bundle_key, graph_uri, uri)


def move_activity_scope(
    old_endpoint: str, old_bundle: str | None, new_endpoint: str,
    new_bundle: str | None = None, graph_uri: str | None = None,
) -> None:
    """Keep activity reachable when an endpoint or data bundle is renamed."""
    if old_endpoint == new_endpoint and (new_bundle is None or new_bundle == old_bundle):
        return
    with _lock:
        for path in (activity_path(), viewed_path()):
            if not path.exists():
                continue
            events = _load(path)
            changed = False
            for event in events:
                if event.get("endpoint") != old_endpoint:
                    continue
                if old_bundle is not None and (
                    event.get("bundle") != old_bundle
                    or event.get("graph") != (graph_uri or "")
                ):
                    continue
                event["endpoint"] = new_endpoint
                if new_bundle is not None:
                    event["bundle"] = new_bundle
                changed = True
            if changed:
                _write(path, events)
