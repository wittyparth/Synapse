"""Connector service implementations."""

from app.services.connectors.base import (
    BaseConnector,
    ConnectorAuthResult,
    ConnectorDocument,
    SyncResult,
)
from app.services.connectors.confluence import ConfluenceConnector
from app.services.connectors.github import GitHubConnector
from app.services.connectors.google_drive import GoogleDriveConnector
from app.services.connectors.jira import JiraConnector
from app.services.connectors.notion import NotionConnector
from app.services.connectors.slack import SlackConnector

__all__ = [
    "BaseConnector",
    "ConfluenceConnector",
    "ConnectorAuthResult",
    "ConnectorDocument",
    "GitHubConnector",
    "GoogleDriveConnector",
    "JiraConnector",
    "NotionConnector",
    "SlackConnector",
    "SyncResult",
]
