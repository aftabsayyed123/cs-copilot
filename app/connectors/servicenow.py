"""ServiceNow Table API: read an incident by number, add work notes.

Docs: GET /api/now/table/incident?sysparm_query=number=INC0010001, PATCH /api/now/table/incident/{sys_id}
"""
import re

import httpx

from app.connectors.base import ConnectorError, ExternalTicket

NUMBER = re.compile(r"^INC\d{7}$")


class ServiceNowConnector:
    def __init__(self, instance: str, user: str, password: str, client: httpx.Client | None = None):
        self.client = client or httpx.Client(base_url=f"https://{instance}.service-now.com",
                                             auth=(user, password), timeout=10,
                                             headers={"Accept": "application/json"})

    def _incident(self, number: str) -> dict:
        if not NUMBER.match(number):
            raise ConnectorError("Invalid incident number")
        try:
            response = self.client.get("/api/now/table/incident", params={
                "sysparm_query": f"number={number}", "sysparm_limit": 1, "sysparm_display_value": "true"})
            response.raise_for_status()
        except httpx.HTTPError as error:
            raise ConnectorError(f"ServiceNow request failed: {type(error).__name__}") from error
        rows = response.json()["result"]
        if not rows:
            raise ConnectorError("Incident not found")
        return rows[0]

    def fetch_ticket(self, external_id: str) -> ExternalTicket:
        row = self._incident(external_id)
        caller = row.get("caller_id") or {}
        name = caller.get("display_value", "Unknown") if isinstance(caller, dict) else str(caller)
        return ExternalTicket(row["number"], row["short_description"], name,
                              row.get("u_caller_email") or "unknown@example.com",
                              [{"author": "customer", "body": row.get("description") or row["short_description"]}])

    def add_internal_note(self, external_id: str, body: str) -> None:
        sys_id = self._incident(external_id)["sys_id"]
        try:
            response = self.client.patch(f"/api/now/table/incident/{sys_id}", json={"work_notes": body})
            response.raise_for_status()
        except httpx.HTTPError as error:
            raise ConnectorError(f"ServiceNow update failed: {type(error).__name__}") from error
