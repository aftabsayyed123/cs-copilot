"""An in-memory connector for demos and tests, shaped exactly like the real ones."""
from app.connectors.base import ConnectorError, ExternalTicket

SAMPLE = {
    "1001": ExternalTicket("1001", "Charged twice for my order", "Ravi Shah", "ravi.shah@example.com",
                           [{"author": "customer", "body": "I was charged twice for order ORD-55821. Please refund the extra charge, it's ridiculous!"}]),
    "INC0010001": ExternalTicket("INC0010001", "App login not working", "Meera Iyer", "meera@example.com",
                                 [{"author": "customer", "body": "I can't log in to the app since this morning, it says error 403."}]),
}


class MockConnector:
    def __init__(self):
        self.notes: list[tuple[str, str]] = []

    def fetch_ticket(self, external_id: str) -> ExternalTicket:
        if external_id not in SAMPLE:
            raise ConnectorError("Ticket not found")
        return SAMPLE[external_id]

    def add_internal_note(self, external_id: str, body: str) -> None:
        self.notes.append((external_id, body))
