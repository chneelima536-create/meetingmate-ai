"""Security and compliance audit logging service."""

import json
import logging
from typing import Any

from sqlalchemy.orm import Session

from app.models.audit import AuditLog

logger = logging.getLogger("meetmind.audit")


def record_audit(
    db: Session,
    *,
    action: str,
    resource_type: str,
    resource_id: str | int | None = None,
    user_id: int | None = None,
    status: str = "success",
    ip_address: str | None = None,
    details: dict[str, Any] | None = None,
    commit: bool = False,
) -> AuditLog | None:
    """Append an immutable audit log entry without interrupting primary workflows."""
    try:
        entry = AuditLog(
            user_id=user_id,
            action=action[:80],
            resource_type=resource_type[:48],
            resource_id=str(resource_id)[:64] if resource_id is not None else None,
            status=status[:24],
            ip_address=ip_address[:64] if ip_address else None,
            details_json=json.dumps(details, ensure_ascii=False, default=str) if details else None,
        )
        db.add(entry)
        if commit:
            db.commit()
        else:
            db.flush()
        return entry
    except Exception as exc:
        logger.warning("Audit log write skipped (%s/%s): %s", resource_type, action, exc)
        return None
