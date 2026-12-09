"""Protected audit log endpoints for user security & compliance visibility."""

import json
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.core.dependencies import ensure_utc, get_current_user
from app.database.connection import get_db
from app.models.audit import AuditLog
from app.models.user import User
from app.services import audit_service, backup_service

router = APIRouter(prefix="/api/audit-logs", tags=["Audit Logs"])


class AuditLogRead(BaseModel):
    """Serialized audit trail record."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int | None = None
    action: str
    resource_type: str
    resource_id: str | None = None
    status: str
    ip_address: str | None = None
    details: dict | None = None
    created_at: datetime


@router.get("", response_model=list[AuditLogRead])
def list_my_audit_logs(
    resource_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[AuditLogRead]:
    """List security and activity audit logs belonging to the authenticated user."""
    query = db.query(AuditLog).filter(AuditLog.user_id == current_user.id)
    if resource_type and resource_type.strip():
        query = query.filter(AuditLog.resource_type == resource_type.strip())

    rows = query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit).all()
    results: list[AuditLogRead] = []
    for row in rows:
        parsed_details = None
        if row.details_json:
            try:
                parsed_details = json.loads(row.details_json)
            except json.JSONDecodeError:
                parsed_details = None
        results.append(
            AuditLogRead(
                id=row.id,
                user_id=row.user_id,
                action=row.action,
                resource_type=row.resource_type,
                resource_id=row.resource_id,
                status=row.status,
                ip_address=row.ip_address,
                details=parsed_details,
                created_at=ensure_utc(row.created_at),
            )
        )
    return results


@router.get("/backups")
def list_database_backups(
    _current_user: User = Depends(get_current_user),
) -> dict[str, list[dict]]:
    """List available SQLite backups stored in BACKUP_DIR."""
    return {"backups": backup_service.list_sqlite_backups()}


@router.post("/backup", status_code=201)
def trigger_database_backup(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Create a verified point-in-time SQLite database backup and log the audit event."""
    result = backup_service.create_sqlite_backup()
    audit_service.record_audit(
        db,
        action="system.backup",
        resource_type="database",
        resource_id=result["filename"],
        user_id=current_user.id,
        details={"size_bytes": result["size_bytes"]},
    )
    db.commit()
    return result
