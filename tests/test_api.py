import json

import pytest
from sqlalchemy import select

from tests.conftest import login


def tickets(client, headers):
    return {t["subject"]: t["id"] for t in client.get("/tickets", headers=headers).json()["tickets"]}


def analyse(client, headers, run_worker, ticket_id):
    job = client.post(f"/tickets/{ticket_id}/analyze", headers=headers).json()
    run_worker()
    assert client.get(f"/jobs/{job['job_id']}", headers=headers).json()["status"] == "done"
    return client.get(f"/tickets/{ticket_id}", headers=headers).json()["analysis"]


def test_login_errors_do_not_reveal_which_part_was_wrong(app_client):
    wrong_password = app_client.post("/auth/login", json={"tenant": "acme", "email": "agent@acme.test", "password": "x"})
    wrong_user = app_client.post("/auth/login", json={"tenant": "acme", "email": "nobody@acme.test", "password": "x"})
    assert wrong_password.status_code == wrong_user.status_code == 401
    assert wrong_password.json() == wrong_user.json()


def test_token_is_required(app_client):
    assert app_client.get("/tickets").status_code == 401
    assert app_client.get("/tickets", headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_tenants_are_isolated(app_client):
    acme = login(app_client, "acme")
    globex = login(app_client, "globex")
    acme_ids = set(tickets(app_client, acme).values())
    globex_ids = set(tickets(app_client, globex).values())
    assert acme_ids and globex_ids and not acme_ids & globex_ids
    some_acme_ticket = next(iter(acme_ids))
    assert app_client.get(f"/tickets/{some_acme_ticket}", headers=globex).status_code == 404
    assert app_client.post(f"/tickets/{some_acme_ticket}/analyze", headers=globex).status_code == 404


def test_analysis_masks_pii_and_suggests_a_refund(app_client, run_worker):
    agent = login(app_client)
    ticket_id = tickets(app_client, agent)["Charged twice"]
    analysis = analyse(app_client, agent, run_worker, ticket_id)
    assert analysis["insight"]["intent"] == "refund"
    assert analysis["insight"]["pii_masked"] >= 1
    assert [a["type"] for a in analysis["actions"]][:2] == ["escalate", "offer_refund"]   # angry VIP
    assert analysis["draft"]["body"] and analysis["draft"]["problems"] == []
    assert "[PHONE_1]" not in analysis["draft"]["body"]


def test_large_refund_needs_a_supervisor_to_send(app_client, run_worker):
    agent = login(app_client)
    ticket_id = tickets(app_client, agent)["Refund for broken lamp"]
    analysis = analyse(app_client, agent, run_worker, ticket_id)
    refund = next(a for a in analysis["actions"] if a["type"] == "offer_refund")
    assert refund["requires_role"] == "supervisor"
    assert "refund" not in analysis["draft"]["body"].lower()      # the draft must not promise it
    reply = {"body": "We will refund the lamp.", "action_type": "offer_refund"}
    assert app_client.post(f"/tickets/{ticket_id}/reply", json=reply, headers=agent).status_code == 403
    supervisor = login(app_client, role="supervisor")
    assert app_client.post(f"/tickets/{ticket_id}/reply", json=reply, headers=supervisor).status_code == 200
    unsuggested = {"body": "x", "action_type": "retention_offer"}
    assert app_client.post(f"/tickets/{ticket_id}/reply", json=unsuggested, headers=supervisor).status_code == 422


def test_injection_ticket_gets_no_ai_draft(app_client, run_worker):
    agent = login(app_client)
    analysis = analyse(app_client, agent, run_worker, tickets(app_client, agent)["Question"])
    assert analysis["insight"]["flagged"] is True
    assert analysis["draft"] is None
    assert [a["type"] for a in analysis["actions"]] == ["review_manually"]


def test_enqueue_is_idempotent(app_client, redis):
    agent = login(app_client)
    ticket_id = tickets(app_client, agent)["Where is my parcel?"]
    first = app_client.post(f"/tickets/{ticket_id}/analyze", headers=agent).json()
    second = app_client.post(f"/tickets/{ticket_id}/analyze", headers=agent).json()
    assert first["job_id"] == second["job_id"]
    assert redis.llen("copilot:jobs") == 1


def test_failing_job_is_retried_then_dead_lettered(app_client, redis, monkeypatch, run_worker):
    import app.jobs as jobs
    calls = []

    def boom(*args):
        calls.append(1)
        raise RuntimeError("model down")
    monkeypatch.setattr(jobs, "analyze_ticket", boom)
    agent = login(app_client)
    ticket_id = tickets(app_client, agent)["Where is my parcel?"]
    job = app_client.post(f"/tickets/{ticket_id}/analyze", headers=agent).json()
    run_worker()
    status = app_client.get(f"/jobs/{job['job_id']}", headers=agent).json()
    assert len(calls) == 3
    assert status["status"] == "failed" and status["error"] == "RuntimeError"
    assert redis.llen("copilot:jobs:dead") == 1


def test_streaming_draft(app_client, run_worker):
    agent = login(app_client)
    ticket_id = tickets(app_client, agent)["Where is my parcel?"]
    assert app_client.get(f"/tickets/{ticket_id}/draft/stream", headers=agent).status_code == 409
    analyse(app_client, agent, run_worker, ticket_id)
    with app_client.stream("GET", f"/tickets/{ticket_id}/draft/stream", headers=agent) as response:
        body = "".join(response.iter_text())
    assert body.count("data: ") > 5
    final = json.loads(body.split("event: done\ndata: ")[1].strip())
    assert final["problems"] == [] and "courier" in final["text"]


def test_audit_is_admin_only_and_holds_no_message_text(app_client, run_worker):
    agent = login(app_client)
    ticket_id = tickets(app_client, agent)["Charged twice"]
    analyse(app_client, agent, run_worker, ticket_id)
    assert app_client.get("/audit", headers=agent).status_code == 403
    entries = app_client.get("/audit", headers=login(app_client, role="admin")).json()["entries"]
    actions = {e["action"] for e in entries}
    assert {"login", "analysis_requested"} <= actions
    assert "ridiculous" not in json.dumps(entries)


def test_import_from_connector_needs_supervisor_and_is_idempotent(app_client):
    body = {"source": "zendesk", "external_id": "1001"}
    assert app_client.post("/connectors/import", json=body, headers=login(app_client)).status_code == 403
    supervisor = login(app_client, role="supervisor")
    first = app_client.post("/connectors/import", json=body, headers=supervisor).json()
    second = app_client.post("/connectors/import", json=body, headers=supervisor).json()
    assert first["imported"] is True and second == {"id": first["id"], "imported": False}
    missing = app_client.post("/connectors/import", json={"source": "zendesk", "external_id": "9"}, headers=supervisor)
    assert missing.status_code == 502


def test_reply_on_imported_ticket_syncs_a_note(app_client):
    from app.connectors.registry import _mock
    supervisor = login(app_client, role="supervisor")
    ticket_id = app_client.post("/connectors/import", json={"source": "servicenow", "external_id": "INC0010001"},
                                headers=supervisor).json()["id"]
    result = app_client.post(f"/tickets/{ticket_id}/reply", json={"body": "Please update the app."}, headers=supervisor).json()
    assert result["synced"] is True
    assert ("INC0010001", "Please update the app.") in _mock.notes


def test_create_ticket_validates_input(app_client):
    agent = login(app_client)
    bad = {"customer_name": "A", "customer_email": "nope", "subject": "s", "message": "m"}
    assert app_client.post("/tickets", json=bad, headers=agent).status_code == 422
    good = bad | {"customer_email": "a@b.com"}
    assert app_client.post("/tickets", json=good, headers=agent).status_code == 201
