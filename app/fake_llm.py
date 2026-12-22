"""Deterministic offline stand-ins for the AI steps (tests, CI, demos without a key)."""
import re

INTENTS = [
    ("cancellation", r"cancel|close my account|switch(ing)? (to|provider)|leave you"),
    ("refund", r"refund|money back|reimburse|charged twice"),
    ("delivery", r"deliver|shipping|shipment|parcel|courier|tracking|not arrived|hasn't arrived"),
    ("technical", r"error|crash|not working|doesn't work|bug|login|password|app|outage|down"),
    ("billing", r"invoice|bill|charge|payment|subscription fee"),
    ("account", r"account|email address|profile"),
    ("complaint", r"complain|terrible|worst|unacceptable|rude"),
]


def fake_insight(conversation: str) -> dict:
    lower = conversation.lower()
    intent = next((name for name, pattern in INTENTS if re.search(pattern, lower)), "other")
    angry = len(re.findall(r"terrible|worst|unacceptable|angry|furious|ridiculous|disgusting|!!", lower))
    sentiment = "very_negative" if angry >= 2 else "negative" if angry == 1 or "disappointed" in lower else "neutral"
    if re.search(r"thank|great|love", lower) and sentiment == "neutral":
        sentiment = "positive"
    churn = "high" if re.search(r"cancel|switch(ing)? (to|provider)|leave you|competitor", lower) else (
        "medium" if sentiment == "very_negative" else "low")
    urgency = "high" if re.search(r"urgent|asap|today|outage|down|immediately", lower) else (
        "medium" if sentiment != "neutral" else "low")
    order_ids = re.findall(r"\b(?:ORD|ORDER|#)[-\s]?\d{3,}\b", conversation, re.IGNORECASE)[:10]
    first = next((line for line in conversation.splitlines() if line.startswith("customer:")), conversation)
    summary = first.removeprefix("customer:").strip()[:240] or "Customer message"
    resolved = bool(re.search(r"came through|all good|resolved|sorted now|works now", lower))
    remedy = "replacement" if re.search(r"right one|replacement|replace it|wrong (colour|color|size|item)", lower) else (
        "refund" if intent == "refund" else "cancellation" if intent == "cancellation" else "other")
    topic = "subscription" if re.search(r"subscription|membership", lower) else (
        "service" if re.search(r"internet|network|outage", lower) else "order" if order_ids else "other")
    delivered = True if re.search(r"arrived|came \d|received|delivered", lower) and not re.search(
        r"not arrived|hasn't arrived|not received", lower) else None
    if resolved:
        sentiment, churn = "positive", "low"
    return {"summary": summary, "intent": intent, "sentiment": sentiment, "urgency": urgency,
            "churn_risk": churn, "order_ids": order_ids, "customer_asks": [summary[:120]],
            "issue_resolved": resolved, "requested_remedy": remedy, "topic": topic, "order_delivered": delivered}


def fake_reply(insight: dict, articles: list[dict], primary_action: dict) -> dict:
    if primary_action["type"] == "close_ticket":
        return {"body": "Hi,\n\nThanks for letting us know, I'm glad everything is sorted.\n\nBest regards,\nCustomer Support",
                "cited_article_ids": []}
    opener = "I'm sorry about the trouble, and thank you for your patience." if insight["sentiment"] in (
        "negative", "very_negative") else "Thanks for getting in touch."
    steps = {
        "offer_refund": "I can arrange a refund for this order, and you will receive a confirmation email once it is processed.",
        "ask_order_details": "Could you share your order number so I can look into the refund?",
        "check_shipment": "I'm checking the shipment status with our courier now and will update you shortly.",
        "share_article": "Here are the steps that usually fix this: " + (articles[0]["body"][:200] if articles else ""),
        "engineering_ticket": "I've passed this to our engineering team and will update you as soon as I hear back.",
        "retention_offer": "Before you decide, I'd like to see what we can do to make this right for you.",
        "escalate": "I've asked a senior colleague to look at this with me.",
        "close_ticket": "I'm glad everything is sorted, and thank you for letting us know.",
        "goodwill_gesture": "I'm sorry it arrived late. I'm arranging a goodwill voucher for you as an apology.",
        "arrange_replacement": "I'm arranging the correct item for you as a priority replacement.",
        "check_billing": "I'm checking your account for the duplicate charge now.",
    }
    middle = steps.get(primary_action["type"], "I'm looking into this for you now.")
    if primary_action.get("requires_role") != "agent":       # never promise what the agent can't authorise
        middle = "I've asked a colleague to review this and will confirm the next step shortly."
    return {"body": f"Hi,\n\n{opener} {middle}\n\nBest regards,\nCustomer Support",
            "cited_article_ids": [articles[0]["id"]] if primary_action["type"] == "share_article" and articles else []}


def fake_stream(text: str):
    for word in text.split(" "):
        yield word + " "
