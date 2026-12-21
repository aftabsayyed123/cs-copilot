import os

from app.connectors.mock import MockConnector
from app.connectors.servicenow import ServiceNowConnector
from app.connectors.zendesk import ZendeskConnector

_mock = MockConnector()


def get_connector(source: str):
    """Real connector when its credentials are set, otherwise the mock (so demos work out of the box)."""
    if source == "zendesk" and os.getenv("ZENDESK_SUBDOMAIN"):
        return ZendeskConnector(os.environ["ZENDESK_SUBDOMAIN"], os.environ["ZENDESK_EMAIL"], os.environ["ZENDESK_API_TOKEN"])
    if source == "servicenow" and os.getenv("SERVICENOW_INSTANCE"):
        return ServiceNowConnector(os.environ["SERVICENOW_INSTANCE"], os.environ["SERVICENOW_USER"],
                                   os.environ["SERVICENOW_PASSWORD"])
    if source in ("zendesk", "servicenow"):
        return _mock
    raise ValueError(f"Unknown source {source}")
