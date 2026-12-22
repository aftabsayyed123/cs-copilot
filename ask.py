"""Type a customer message, get the Copilot's analysis, next actions and draft reply.

python ask.py                (real model if OPENAI_API_KEY is in .env; throwaway database, no Docker)

Commands while running:  :plan vip   :order 240   :tenant globex   :new (start a new ticket)   :quit
After a reply you can type the customer's next message to continue the same conversation.
"""
import os
import tempfile

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/ask.sqlite"

from app.db import Base, Customer, Message, Ticket, make_engine, make_sessionmaker  # noqa: E402
from app.llm import llm_mode, model_name  # noqa: E402
from app.pii import mask  # noqa: E402
from app.seed import seed  # noqa: E402
from app.service import analyze_ticket  # noqa: E402
from app.usage import TOTALS  # noqa: E402

BOLD, DIM, RED, GREEN, END = "\033[1m", "\033[2m", "\033[31m", "\033[32m", "\033[0m"


def show(analysis) -> None:
    i = analysis.insight
    flag = f"  {RED}FLAGGED{END}" if i.get("flagged") else ""
    print(f"\n{BOLD}Insight{END}  intent={i['intent']}  sentiment={i['sentiment']}  urgency={i['urgency']}  "
          f"churn={i['churn_risk']}  personal data hidden={i.get('pii_masked', 0)}{flag}")
    print(f"{DIM}{i['summary']}{END}")
    print(f"\n{BOLD}Next best actions{END}")
    for number, a in enumerate(analysis.actions, 1):
        print(f"  {number}. {a['label']}  {DIM}— {a['reason']} (needs {a['requires_role']}){END}")
    if analysis.draft:
        print(f"\n{BOLD}Draft reply{END}")
        print("  " + analysis.draft["body"].replace("\n", "\n  "))
        for source in analysis.draft.get("cited", []):
            print(f"  {DIM}Source: {source['title']}{END}")
        for problem in analysis.draft.get("problems", []):
            print(f"  {RED}⚠ {problem}{END}")
    else:
        print(f"\n{RED}No AI draft: write this reply yourself.{END}")
    print(f"\n{DIM}Cost so far: ${TOTALS['cost_usd']:.4f} over {TOTALS['ai_calls']} AI calls{END}\n")


def main() -> None:
    engine = make_engine(os.environ["DATABASE_URL"])
    Base.metadata.create_all(engine)
    Session = make_sessionmaker(engine)
    settings = {"tenant": "acme", "plan": "standard", "order": None}
    ticket_id = None
    print(f"{BOLD}Support Copilot{END}  mode={llm_mode()} model={model_name()}")
    if llm_mode() != "openai":
        print(f"{RED}No OPENAI_API_KEY found: using the offline keyword model.{END}")
    print(f"{DIM}Type a customer message. Commands: :plan vip|premium|standard  :order 240  :tenant acme|globex  :new  :quit{END}\n")

    with Session() as session:
        seed(session, "not-used-here")
        while True:
            try:
                text = input(f"{GREEN}customer>{END} ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not text:
                continue
            if text in (":quit", ":q", "exit"):
                break
            if text.startswith(":"):
                command, _, value = text[1:].partition(" ")
                if command == "plan" and value in ("standard", "premium", "vip"):
                    settings["plan"] = value
                elif command == "order":
                    settings["order"] = float(value) if value else None
                elif command == "tenant" and value in ("acme", "globex"):
                    settings["tenant"] = value
                elif command != "new":
                    print("Unknown command")
                    continue
                ticket_id = None                       # any setting change starts a fresh ticket
                print(f"{DIM}New ticket: tenant={settings['tenant']} plan={settings['plan']} order={settings['order']}{END}")
                continue

            if ticket_id is None:
                customer = Customer(tenant_id=settings["tenant"], name="Customer", email="customer@example.com",
                                    plan=settings["plan"], lifetime_value=2000 if settings["plan"] != "standard" else 100)
                session.add(customer)
                session.flush()
                ticket = Ticket(tenant_id=settings["tenant"], customer_id=customer.id,
                                subject=mask(text)[0][:80], order_value=settings["order"])
                session.add(ticket)
                session.flush()
                ticket_id = ticket.id
            session.add(Message(tenant_id=settings["tenant"], ticket_id=ticket_id, author="customer", body=text))
            session.commit()
            session.expire_all()                        # reload the ticket with its new message
            show(analyze_ticket(session, settings["tenant"], ticket_id, refund_auto_limit=100))
    print(f"Total cost: ${TOTALS['cost_usd']:.4f}")


if __name__ == "__main__":
    main()
