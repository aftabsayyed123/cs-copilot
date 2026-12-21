import httpx
import pytest

from app.connectors.base import ConnectorError
from app.connectors.servicenow import ServiceNowConnector
from app.connectors.zendesk import ZendeskConnector


def zendesk(handler):
    return ZendeskConnector("x", "a@b.com", "t", client=httpx.Client(base_url="https://x.zendesk.com",
                                                                     transport=httpx.MockTransport(handler)))


def test_zendesk_reads_ticket_and_public_comments():
    def handler(request):
        if request.url.path == "/api/v2/tickets/42.json":
            return httpx.Response(200, json={"ticket": {"id": 42, "subject": "Help", "requester_id": 7}})
        return httpx.Response(200, json={
            "comments": [{"author_id": 7, "body": "My order is late", "public": True},
                         {"author_id": 9, "body": "internal", "public": False},
                         {"author_id": 9, "body": "We are checking", "public": True}],
            "users": [{"id": 7, "name": "Ana", "email": "ana@example.com"}]})
    ticket = zendesk(handler).fetch_ticket("42")
    assert ticket.requester_email == "ana@example.com"
    assert [c["author"] for c in ticket.comments] == ["customer", "agent"]


def test_zendesk_note_is_private():
    seen = {}

    def handler(request):
        seen["body"] = request.content
        return httpx.Response(200, json={})
    zendesk(handler).add_internal_note("42", "hello")
    assert b'"public":false' in seen["body"].replace(b" ", b"")


def test_zendesk_errors_become_connector_errors():
    with pytest.raises(ConnectorError):
        zendesk(lambda r: httpx.Response(500)).fetch_ticket("42")
    with pytest.raises(ValueError):
        zendesk(lambda r: httpx.Response(200)).fetch_ticket("../admin")


def test_servicenow_reads_and_writes():
    calls = []

    def handler(request):
        calls.append((request.method, request.url.path))
        if request.method == "GET":
            return httpx.Response(200, json={"result": [{"number": "INC0010001", "sys_id": "abc", "short_description": "VPN down",
                                                         "description": "VPN fails since 9am", "caller_id": {"display_value": "Raj"}}]})
        return httpx.Response(200, json={"result": {}})
    connector = ServiceNowConnector("dev1", "u", "p", client=httpx.Client(base_url="https://dev1.service-now.com",
                                                                          transport=httpx.MockTransport(handler)))
    ticket = connector.fetch_ticket("INC0010001")
    assert ticket.requester_name == "Raj" and ticket.comments[0]["body"] == "VPN fails since 9am"
    connector.add_internal_note("INC0010001", "note")
    assert ("PATCH", "/api/now/table/incident/abc") in calls
    with pytest.raises(ConnectorError):
        connector.fetch_ticket("INC1; DROP")
