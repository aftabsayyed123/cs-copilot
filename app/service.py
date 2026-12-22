"""The analysis pipeline for one ticket. Every query is scoped by tenant_id."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import Analysis, Ticket
from app.guardrails import check_reply, looks_like_injection
from app.intelligence import Insight, extract_insight
from app.kb import search_articles
from app.llm import model_name
from app.nba import next_best_actions
from app.pii import mask, unmask
from app.replies import draft_reply

FALLBACK = Insight(summary="Automatic analysis failed; please read the conversation.", intent="other",
                   sentiment="neutral", urgency="medium", churn_risk="low")


class NotFound(Exception):
    pass


def get_ticket(session: Session, tenant_id: str, ticket_id: int) -> Ticket:
    ticket = session.scalar(select(Ticket).where(Ticket.id == ticket_id, Ticket.tenant_id == tenant_id))
    if ticket is None:
        raise NotFound(ticket_id)          # another tenant's ticket looks exactly like a missing one
    return ticket


def conversation_text(ticket: Ticket) -> str:
    return "\n".join(f"{m.author}: {m.body}" for m in ticket.messages)


def prepare(session: Session, tenant_id: str, ticket: Ticket):
    """Shared by the batch analysis and the streaming endpoint."""
    raw = conversation_text(ticket)
    flagged = any(looks_like_injection(m.body) for m in ticket.messages if m.author == "customer")
    masked, mapping = mask(raw)
    return raw, masked, mapping, flagged


def analyze_ticket(session: Session, tenant_id: str, ticket_id: int, refund_auto_limit: float) -> Analysis:
    ticket = get_ticket(session, tenant_id, ticket_id)
    _, masked, mapping, flagged = prepare(session, tenant_id, ticket)

    if flagged:
        insight = FALLBACK.model_copy(update={"summary": "Flagged: the message tries to give the AI instructions. Read it yourself; no AI draft."})
    else:
        insight = extract_insight(masked) or FALLBACK
    articles = search_articles(session, tenant_id, f"{ticket.subject} {insight.summary}")
    article_dicts = [{"id": a.id, "title": a.title, "body": a.body} for a in articles]
    actions = next_best_actions(insight, ticket.customer, ticket, refund_auto_limit, flagged, bool(articles))

    draft = None
    if not flagged:
        primary = actions[0]
        others = [a for a in actions[1:] if a["type"] != "send_reply" and a["requires_role"] == "agent"]
        reply = draft_reply(masked, insight.model_dump(), article_dicts, primary, others)
        if reply is None:
            draft = {"body": "", "problems": ["The AI draft was unusable; write the reply by hand"], "cited": []}
        else:
            problems = check_reply(reply.body, {a.id for a in articles}, reply.cited_article_ids, set(mapping))
            draft = {"body": unmask(reply.body, mapping), "problems": problems,
                     "cited": [a for a in article_dicts if a["id"] in reply.cited_article_ids]}

    insight_dict = insight.model_dump() | {"flagged": flagged, "pii_masked": len(mapping)}
    analysis = Analysis(tenant_id=tenant_id, ticket_id=ticket.id, insight=insight_dict, actions=actions,
                        draft=draft, model=model_name())
    session.add(analysis)
    session.commit()
    return analysis


def latest_analysis(session: Session, tenant_id: str, ticket_id: int) -> Analysis | None:
    return session.scalar(select(Analysis).where(Analysis.tenant_id == tenant_id, Analysis.ticket_id == ticket_id)
                          .order_by(Analysis.id.desc()).limit(1))
