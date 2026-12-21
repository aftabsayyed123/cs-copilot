import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import jwt
import redis as redis_lib
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import audit
from app.config import get_settings
from app.connectors.base import ConnectorError
from app.connectors.registry import get_connector
from app.db import AuditLog, Base, Customer, Job, Message, Ticket, User, make_engine, make_sessionmaker
from app.jobs import enqueue
from app.kb import search_articles
from app.llm import llm_mode
from app.logging_setup import setup_logging
from app.intelligence import Insight
from app.replies import stream_reply
from app.security import create_token, decode_token, has_role, verify_password
from app.service import NotFound, get_ticket, latest_analysis, prepare

VERSION = "1.0.0"
setup_logging()
logger = logging.getLogger("copilot.api")
STATIC = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    if len(settings.jwt_secret) < 32:
        raise RuntimeError("JWT_SECRET must be set and at least 32 characters long")
    engine = make_engine(settings.database_url)
    Base.metadata.create_all(engine)
    app.state.settings = settings
    app.state.sessionmaker = make_sessionmaker(engine)
    app.state.redis = getattr(app.state, "redis_override", None) or redis_lib.Redis.from_url(settings.redis_url)
    yield
    engine.dispose()


app = FastAPI(title="Customer Service Copilot", version=VERSION, lifespan=lifespan)


@app.middleware("http")
async def request_log(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    started = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    logger.info("request", extra={"request_id": request_id, "method": request.method, "path": request.url.path,
                                  "status": response.status_code, "ms": round((time.perf_counter() - started) * 1000)})
    return response


def db(request: Request):
    with request.app.state.sessionmaker() as session:
        yield session


def principal(request: Request, authorization: str | None = Header(default=None)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Missing bearer token")
    try:
        return decode_token(request.app.state.settings.jwt_secret, authorization.removeprefix("Bearer "))
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid or expired token")


def require(role: str):
    def check(user: dict = Depends(principal)) -> dict:
        if not has_role(user["role"], role):
            raise HTTPException(403, f"Requires role {role}")
        return user
    return check


def ticket_or_404(session, user: dict, ticket_id: int) -> Ticket:
    try:
        return get_ticket(session, user["tenant"], ticket_id)
    except NotFound:
        raise HTTPException(404, "Ticket not found")


# ---------- schemas ----------
class LoginIn(BaseModel):
    tenant: str = Field(max_length=40)
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class TicketIn(BaseModel):
    customer_name: str = Field(min_length=1, max_length=120)
    customer_email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)
    subject: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=5000)
    order_value: float | None = Field(default=None, ge=0, le=1_000_000)


class MessageIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


class ReplyIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)
    action_type: str = Field(default="send_reply", max_length=40)


class ImportIn(BaseModel):
    source: Literal["zendesk", "servicenow"]
    external_id: str = Field(min_length=1, max_length=64)


# ---------- routes ----------
@app.get("/health")
def health(request: Request):
    try:
        request.app.state.redis.ping()
        redis_ok = True
    except redis_lib.RedisError:
        redis_ok = False
    return {"status": "ok" if redis_ok else "degraded", "version": VERSION, "llm_mode": llm_mode(), "redis": redis_ok}


@app.get("/")
@app.get("/ui")
def ui():
    return FileResponse(STATIC / "index.html")


@app.post("/auth/login")
def login(body: LoginIn, request: Request, session=Depends(db)):
    user = session.scalar(select(User).where(User.tenant_id == body.tenant, User.email == body.email.lower()))
    if user is None or not user.active or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Wrong tenant, email or password")     # same message: no account probing
    settings = request.app.state.settings
    token = create_token(settings.jwt_secret, user.email, user.tenant_id, user.role, settings.jwt_minutes)
    audit.record(session, {"tenant": user.tenant_id, "sub": user.email}, "login", f"user:{user.id}")
    session.commit()
    return {"access_token": token, "token_type": "bearer", "role": user.role, "tenant": user.tenant_id}


@app.get("/me")
def me(user: dict = Depends(principal)):
    return {"email": user["sub"], "tenant": user["tenant"], "role": user["role"]}


@app.get("/tickets")
def list_tickets(user: dict = Depends(require("agent")), session=Depends(db)):
    tickets = session.scalars(select(Ticket).where(Ticket.tenant_id == user["tenant"]).order_by(Ticket.id.desc()).limit(100)).all()
    rows = []
    for t in tickets:
        analysis = latest_analysis(session, user["tenant"], t.id)
        insight = analysis.insight if analysis else {}
        rows.append({"id": t.id, "subject": t.subject, "status": t.status, "source": t.source,
                     "customer": t.customer.name, "plan": t.customer.plan,
                     "intent": insight.get("intent"), "sentiment": insight.get("sentiment"),
                     "urgency": insight.get("urgency"), "analyzed": analysis is not None})
    return {"tickets": rows}


def create_ticket_record(session, tenant: str, name: str, email: str, subject: str, comments: list[dict],
                         order_value=None, source="manual", external_id=None) -> Ticket:
    customer = session.scalar(select(Customer).where(Customer.tenant_id == tenant, Customer.email == email.lower()))
    if customer is None:
        customer = Customer(tenant_id=tenant, name=name, email=email.lower())
        session.add(customer)
        session.flush()
    ticket = Ticket(tenant_id=tenant, customer_id=customer.id, subject=subject, order_value=order_value,
                    source=source, external_id=external_id)
    session.add(ticket)
    session.flush()
    for c in comments:
        session.add(Message(tenant_id=tenant, ticket_id=ticket.id, author=c["author"], body=c["body"][:5000]))
    return ticket


@app.post("/tickets", status_code=201)
def create_ticket(body: TicketIn, user: dict = Depends(require("agent")), session=Depends(db)):
    ticket = create_ticket_record(session, user["tenant"], body.customer_name, body.customer_email, body.subject,
                                  [{"author": "customer", "body": body.message}], body.order_value)
    audit.record(session, user, "ticket_created", f"ticket:{ticket.id}")
    session.commit()
    return {"id": ticket.id}


@app.get("/tickets/{ticket_id}")
def ticket_detail(ticket_id: int, user: dict = Depends(require("agent")), session=Depends(db)):
    t = ticket_or_404(session, user, ticket_id)
    analysis = latest_analysis(session, user["tenant"], t.id)
    return {
        "id": t.id, "subject": t.subject, "status": t.status, "source": t.source, "external_id": t.external_id,
        "order_value": t.order_value,
        "customer": {"name": t.customer.name, "email": t.customer.email, "plan": t.customer.plan,
                     "lifetime_value": t.customer.lifetime_value, "open_complaints_90d": t.customer.open_complaints_90d},
        "messages": [{"author": m.author, "body": m.body, "at": m.created_at.isoformat()} for m in t.messages],
        "analysis": None if analysis is None else {"insight": analysis.insight, "actions": analysis.actions,
                                                    "draft": analysis.draft, "model": analysis.model,
                                                    "at": analysis.created_at.isoformat()},
    }


@app.post("/tickets/{ticket_id}/messages", status_code=201)
def add_customer_message(ticket_id: int, body: MessageIn, user: dict = Depends(require("agent")), session=Depends(db)):
    t = ticket_or_404(session, user, ticket_id)
    session.add(Message(tenant_id=t.tenant_id, ticket_id=t.id, author="customer", body=body.body))
    session.commit()
    return {"ok": True}


@app.post("/tickets/{ticket_id}/analyze", status_code=202)
def analyze(ticket_id: int, request: Request, user: dict = Depends(require("agent")), session=Depends(db)):
    t = ticket_or_404(session, user, ticket_id)
    job = enqueue(request.app.state.redis, session, user["tenant"], t.id)
    audit.record(session, user, "analysis_requested", f"ticket:{t.id}", job_id=job.id)
    session.commit()
    return {"job_id": job.id, "status": job.status}


@app.get("/jobs/{job_id}")
def job_status(job_id: str, user: dict = Depends(require("agent")), session=Depends(db)):
    job = session.get(Job, job_id)
    if job is None or job.tenant_id != user["tenant"]:
        raise HTTPException(404, "Job not found")
    return {"job_id": job.id, "status": job.status, "ticket_id": job.ticket_id, "error": job.error}


@app.get("/tickets/{ticket_id}/draft/stream")
def stream_draft(ticket_id: int, request: Request, user: dict = Depends(require("agent")), session=Depends(db)):
    """Server-sent events: the reply appears word by word; the final event says whether it passed the checks."""
    t = ticket_or_404(session, user, ticket_id)
    analysis = latest_analysis(session, user["tenant"], t.id)
    if analysis is None:
        raise HTTPException(409, "Analyse the ticket first")
    if analysis.insight.get("flagged"):
        raise HTTPException(409, "Flagged ticket: write the reply manually")
    _, masked, mapping, _ = prepare(session, user["tenant"], t)
    insight = {k: v for k, v in analysis.insight.items() if k in Insight.model_fields}
    articles = [{"id": a.id, "title": a.title, "body": a.body}
                for a in search_articles(session, user["tenant"], f"{t.subject} {insight['summary']}")]
    primary = analysis.actions[0]

    def events():
        from app.guardrails import check_reply
        from app.pii import unmask
        text = ""
        for piece in stream_reply(masked, insight, articles, primary):
            text += piece
            yield f"data: {json.dumps({'delta': unmask(piece, mapping)})}\n\n"
        problems = check_reply(text, {a['id'] for a in articles}, [], set(mapping))
        final = {"text": unmask(text, mapping), "problems": problems}       # full text: placeholders may span pieces
        yield f"event: done\ndata: {json.dumps(final)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.post("/tickets/{ticket_id}/reply")
def send_reply(ticket_id: int, body: ReplyIn, user: dict = Depends(require("agent")), session=Depends(db)):
    t = ticket_or_404(session, user, ticket_id)
    analysis = latest_analysis(session, user["tenant"], t.id)
    if analysis is not None and body.action_type != "send_reply":
        matching = [a for a in analysis.actions if a["type"] == body.action_type]
        if not matching:
            raise HTTPException(422, "That action was not suggested for this ticket")
        if not has_role(user["role"], matching[0]["requires_role"]):
            raise HTTPException(403, f"'{matching[0]['label']}' needs a {matching[0]['requires_role']}")
    from app.guardrails import PROMISES
    warnings = [f"Contains '{phrase}'" for phrase in PROMISES if phrase in body.body.lower()]
    session.add(Message(tenant_id=t.tenant_id, ticket_id=t.id, author="agent", body=body.body))
    t.status = "pending"
    synced = None
    if t.source in ("zendesk", "servicenow") and t.external_id:
        try:
            get_connector(t.source).add_internal_note(t.external_id, body.body)
            synced = True
        except ConnectorError:
            synced = False                 # the reply is saved here; syncing can be retried
    audit.record(session, user, "reply_sent", f"ticket:{t.id}", action_type=body.action_type, synced=synced,
                 warnings=len(warnings))          # supervisors can sample replies that had warnings
    session.commit()
    return {"ok": True, "synced": synced, "warnings": warnings}


@app.post("/connectors/import", status_code=201)
def import_ticket(body: ImportIn, user: dict = Depends(require("supervisor")), session=Depends(db)):
    existing = session.scalar(select(Ticket).where(Ticket.tenant_id == user["tenant"], Ticket.source == body.source,
                                                   Ticket.external_id == body.external_id))
    if existing:
        return {"id": existing.id, "imported": False}
    try:
        external = get_connector(body.source).fetch_ticket(body.external_id)
    except ConnectorError as error:
        raise HTTPException(502, str(error))
    ticket = create_ticket_record(session, user["tenant"], external.requester_name, external.requester_email,
                                  external.subject, external.comments, source=body.source,
                                  external_id=external.external_id)
    audit.record(session, user, "ticket_imported", f"ticket:{ticket.id}", source=body.source)
    session.commit()
    return {"id": ticket.id, "imported": True}


@app.get("/audit")
def audit_log(limit: int = 100, user: dict = Depends(require("admin")), session=Depends(db)):
    rows = session.scalars(select(AuditLog).where(AuditLog.tenant_id == user["tenant"])
                           .order_by(AuditLog.id.desc()).limit(min(limit, 500))).all()
    return {"entries": [{"at": r.at.isoformat(), "user": r.user_email, "action": r.action, "target": r.target,
                         "detail": r.detail} for r in rows]}
