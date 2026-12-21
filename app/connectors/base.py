from dataclasses import dataclass, field


@dataclass
class ExternalTicket:
    external_id: str
    subject: str
    requester_name: str
    requester_email: str
    comments: list[dict] = field(default_factory=list)       # [{"author": "customer"|"agent", "body": str}]


class ConnectorError(Exception):
    pass
