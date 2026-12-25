import json
import uuid
from datetime import datetime, timezone
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)


def memory_refs(item) -> list[str] | None:
    """None denotes an unusable row. A valid user preference can have zero refs."""
    try:
        refs = json.loads(item.provenance_json)
    except (ValueError, TypeError):
        return None
    if not isinstance(refs, list) or any(not isinstance(ref, str) or not ref.strip() for ref in refs):
        return None
    target = getattr(item, "target", None) or item.scope
    if not refs and target == "project" and item.kind in {"fact", "decision"}:
        return None
    return refs
