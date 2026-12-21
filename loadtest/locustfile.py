"""Load test: pip install locust && locust -f loadtest/locustfile.py --host http://127.0.0.1:8002

Each simulated agent logs in once, then browses tickets, opens one and asks for analysis.
Watch p95 latency of GET /tickets/{id} while the workers drain the queue: the API must stay fast
because the slow AI work happens in the worker, not in the request.
"""
import os
import random

from locust import HttpUser, between, task


class Agent(HttpUser):
    wait_time = between(1, 3)

    def on_start(self):
        response = self.client.post("/auth/login", json={"tenant": "acme", "email": "agent@acme.test",
                                                         "password": os.environ["SEED_PASSWORD"]})
        self.client.headers["Authorization"] = f"Bearer {response.json()['access_token']}"
        self.ids = [t["id"] for t in self.client.get("/tickets").json()["tickets"]]

    @task(5)
    def list_tickets(self):
        self.client.get("/tickets")

    @task(3)
    def open_ticket(self):
        self.client.get(f"/tickets/{random.choice(self.ids)}", name="/tickets/[id]")

    @task(1)
    def analyse(self):
        self.client.post(f"/tickets/{random.choice(self.ids)}/analyze", name="/tickets/[id]/analyze")
