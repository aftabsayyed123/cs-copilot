"""Next best action. AI extracts the insight; these plain rules decide what the agent should do.

Every action says why, and which role may carry it out. Rules are easy to audit, test and change
without touching a prompt.
"""
from app.db import Customer, Ticket
from app.intelligence import Insight


def action(kind: str, label: str, reason: str, role: str = "agent") -> dict:
    return {"type": kind, "label": label, "reason": reason, "requires_role": role}


def next_best_actions(insight: Insight, customer: Customer, ticket: Ticket, refund_auto_limit: float,
                      flagged: bool, has_articles: bool) -> list[dict]:
    if flagged:
        return [action("review_manually", "Review manually",
                       "The message contains instructions aimed at the AI; no automated suggestion", "supervisor")]

    actions = []
    valuable = customer.plan in ("premium", "vip") or customer.lifetime_value >= 1000

    if insight.churn_risk == "high" or (insight.sentiment == "very_negative" and valuable):
        actions.append(action("escalate", "Escalate to a supervisor",
                              f"Churn risk {insight.churn_risk}, sentiment {insight.sentiment}, plan {customer.plan}",
                              "agent"))
    if customer.open_complaints_90d >= 3:
        actions.append(action("assign_senior", "Assign a senior agent",
                              f"{customer.open_complaints_90d} complaints in 90 days"))

    if insight.intent == "refund":
        if ticket.order_value is None:
            actions.append(action("ask_order_details", "Ask for the order number",
                                  "Refund requested but the order value is unknown"))
        elif ticket.order_value <= refund_auto_limit:
            actions.append(action("offer_refund", f"Offer a refund of {ticket.order_value:.2f}",
                                  f"Order value is within the {refund_auto_limit:.0f} agent limit"))
        else:
            actions.append(action("offer_refund", f"Offer a refund of {ticket.order_value:.2f} (needs approval)",
                                  f"Order value is above the {refund_auto_limit:.0f} agent limit", "supervisor"))
    elif insight.intent == "cancellation" and valuable:
        actions.append(action("retention_offer", "Make a retention offer",
                              f"Valuable customer (plan {customer.plan}, value {customer.lifetime_value:.0f})",
                              "supervisor"))
    elif insight.intent == "technical":
        if has_articles:
            actions.append(action("share_article", "Share the help article", "A matching article was found"))
        else:
            actions.append(action("engineering_ticket", "Open an engineering ticket", "No help article matches"))
    elif insight.intent == "delivery":
        actions.append(action("check_shipment", "Check the shipment status",
                              "Delivery question" + (f" about {', '.join(insight.order_ids)}" if insight.order_ids else "")))

    actions.append(action("send_reply", "Send the reply", "Answer the customer"))
    return actions
