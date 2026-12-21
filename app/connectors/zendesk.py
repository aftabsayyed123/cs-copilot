"""Zendesk Support API: read a ticket with its comments, write an internal note.

Docs: GET /api/v2/tickets/{id}.json, GET /api/v2/tickets/{id}/comments.json, PUT /api/v2/tickets/{id}.json
Auth: "{email}/token" + API token (HTTP basic).
"""
import httpx

from app.connectors.base import ConnectorError, ExternalTicket


class ZendeskConnector:
    def __init__(self, subdomain: str, email: str, api_token: str, client: httpx.Client | None = None):
        self.client = client or httpx.Client(base_url=f"https://{subdomain}.zendesk.com",
                                             auth=(f"{email}/token", api_token), timeout=10)

    def _get(self, path: str) -> dict:
        try:
            response = self.client.get(path)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as error:
            raise ConnectorError(f"Zendesk request failed: {type(error).__name__}") from error

    def fetch_ticket(self, external_id: str) -> ExternalTicket:
        ticket = self._get(f"/api/v2/tickets/{int(external_id)}.json")["ticket"]
        data = self._get(f"/api/v2/tickets/{int(external_id)}/comments.json?include=users")
        users = {u["id"]: u for u in data.get("users", [])}
        requester = users.get(ticket["requester_id"], {})
        comments = [{"author": "customer" if c["author_id"] == ticket["requester_id"] else "agent", "body": c["body"]}
                    for c in data["comments"] if c.get("public", True)]
        return ExternalTicket(str(ticket["id"]), ticket["subject"], requester.get("name", "Unknown"),
                              requester.get("email", "unknown@example.com"), comments)

    def add_internal_note(self, external_id: str, body: str) -> None:
        try:
            response = self.client.put(f"/api/v2/tickets/{int(external_id)}.json",
                                       json={"ticket": {"comment": {"body": body, "public": False}}})
            response.raise_for_status()
        except httpx.HTTPError as error:
            raise ConnectorError(f"Zendesk update failed: {type(error).__name__}") from error
