from sqlalchemy.orm import Session

from app.db import AuditLog


def record(session: Session, principal: dict, action: str, target: str, **detail) -> None:
    """Who did what, to which record, in which tenant. Never store message text or personal data here."""
    session.add(AuditLog(tenant_id=principal["tenant"], user_email=principal["sub"], action=action,
                         target=target, detail=detail))
