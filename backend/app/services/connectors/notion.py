"""Notion connector implementation.

Handles OAuth, full/incremental sync, webhook processing, and content extraction
for Notion workspaces via the Notion API.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.core.config import settings
from app.services.connectors.base import (
    BaseConnector,
    ConnectorAuthResult,
    ConnectorDocument,
    SyncResult,
)

logger = logging.getLogger(__name__)

NOTION_API_BASE = "https://api.notion.com/v1"
NOTION_OAUTH_BASE = "https://api.notion.com/v1/oauth"
NOTION_RATE_LIMIT_RPS = 3
NOTION_BURST_LIMIT = 6
NOTION_PAGE_SIZE = 100


class NotionAPIError(Exception):
    """Raised when the Notion API returns an error."""

    def __init__(self, status_code: int, message: str, code: str | None = None) -> None:
        self.status_code = status_code
        self.message = message
        self.code = code
        super().__init__(f"Notion API error {status_code}: {message}")


def _notion_headers(access_token: str) -> dict[str, str]:
    """Build standard Notion API request headers."""
    return {
        "Authorization": f"Bearer {access_token}",
        "Notion-Version": "2022-06-28",
        "Content-Type": "application/json",
    }


def _parse_notion_timestamp(ts: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp from Notion into a timezone-aware datetime."""
    if ts is None:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


def _extract_title(properties: dict[str, Any]) -> str:
    """Extract a human-readable title from Notion page properties.

    Notion pages may have a "title" property or a "Name" property.
    Falls back to "Untitled" if no title is found.
    """
    for key in ("title", "Title", "Name", "name"):
        prop = properties.get(key)
        if prop and prop.get("type") == "title" and prop.get("title"):
            parts = [t.get("plain_text", "") for t in prop["title"] if t.get("plain_text")]
            title = " ".join(parts).strip()
            if title:
                return title
    return "Untitled"


def _extract_author(page: dict[str, Any]) -> tuple[str | None, str | None]:
    """Extract author name and email from page created_by / last_edited_by."""
    created_by = page.get("created_by") or {}
    name = created_by.get("name")
    # Notion OAuth user objects don't expose email by default
    if not name:
        edited_by = page.get("last_edited_by") or {}
        name = edited_by.get("name")
    return name, None


def _rich_text_to_string(rich_text: list[dict[str, Any]]) -> str:
    """Concatenate rich text segments into a plain string."""
    parts: list[str] = []
    for segment in rich_text:
        plain = segment.get("plain_text", "")
        if plain:
            parts.append(plain)
    return "".join(parts)


def _blocks_to_markdown(blocks: list[dict[str, Any]]) -> str:
    """Convert a list of Notion blocks to markdown text.

    Handles common block types: paragraph, heading_1/2/3, bulleted_list_item,
    numbered_list_item, to_do, code, quote, divider, image, and child_page.
    Unknown block types are rendered as plain text if possible.
    """
    lines: list[str] = []
    for block in blocks:
        block_type = block.get("type", "unsupported")
        block_data = block.get(block_type, {})
        rich_text_arr = block_data.get("rich_text", [])
        text = _rich_text_to_string(rich_text_arr)

        match block_type:
            case "paragraph":
                lines.append(text)
                lines.append("")
            case "heading_1":
                lines.append(f"# {text}")
                lines.append("")
            case "heading_2":
                lines.append(f"## {text}")
                lines.append("")
            case "heading_3":
                lines.append(f"### {text}")
                lines.append("")
            case "bulleted_list_item":
                lines.append(f"- {text}")
            case "numbered_list_item":
                lines.append(f"1. {text}")
            case "to_do":
                checked = block_data.get("checked", False)
                checkbox = "[x]" if checked else "[ ]"
                lines.append(f"- {checkbox} {text}")
            case "code":
                lang = block_data.get("language", "")
                lines.append(f"```{lang}")
                lines.append(text)
                lines.append("```")
                lines.append("")
            case "quote":
                lines.append(f"> {text}")
                lines.append("")
            case "divider":
                lines.append("---")
                lines.append("")
            case "image":
                image_data = block_data.get("external", block_data.get("file", {}))
                url = image_data.get("url", "")
                caption = _rich_text_to_string(block_data.get("caption", []))
                alt = caption or "image"
                lines.append(f"![{alt}]({url})")
                lines.append("")
            case "child_page":
                child_title = block_data.get("title", "Sub-page")
                lines.append(f"**[{child_title}]**")
                lines.append("")
            case _:
                if text:
                    lines.append(text)
                    lines.append("")

    return "\n".join(lines).strip()


class NotionConnector(BaseConnector):
    """Notion workspace connector.

    Syncs pages and their content blocks from a Notion workspace into
    normalized ConnectorDocument objects.
    """

    def __init__(self, connector_id: UUID, organization_id: UUID, config: dict[str, Any]) -> None:
        super().__init__(connector_id, organization_id, config)
        self._client_id: str = config.get("client_id") or settings.NOTION_CLIENT_ID
        self._client_secret: str = config.get("client_secret") or settings.NOTION_CLIENT_SECRET

    # ------------------------------------------------------------------
    # OAuth
    # ------------------------------------------------------------------

    def get_authorization_url(self, redirect_uri: str, state: str) -> str:
        """Generate the Notion OAuth authorization URL."""
        params = httpx.QueryParams(
            {
                "client_id": self._client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "owner": "user",
                "state": state,
            }
        )
        return f"{NOTION_OAUTH_BASE}/authorize?{params}"

    @retry(
        retry=retry_if_exception_type((httpx.HTTPError, NotionAPIError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def exchange_code(self, code: str, redirect_uri: str) -> ConnectorAuthResult:
        """Exchange an authorization code for access/refresh tokens."""
        auth = httpx.BasicAuth(username=self._client_id, password=self._client_secret)
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{NOTION_OAUTH_BASE}/token",
                auth=auth,
                json={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
            )
            response.raise_for_status()
            data = response.json()

        access_token = data["access_token"]
        refresh_token = data.get("refresh_token")
        expires_in = data.get("expires_in")
        expires_at: datetime | None = None
        if expires_in:
            expires_at = datetime.now(UTC) + timedelta(seconds=expires_in)

        return ConnectorAuthResult(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_at=expires_at,
            raw_response=data,
        )

    @retry(
        retry=retry_if_exception_type((httpx.HTTPError, NotionAPIError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def refresh_access_token(self, refresh_token: str) -> ConnectorAuthResult:
        """Refresh an expired access token using the refresh token."""
        auth = httpx.BasicAuth(username=self._client_id, password=self._client_secret)
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{NOTION_OAUTH_BASE}/token",
                auth=auth,
                json={
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                },
            )
            response.raise_for_status()
            data = response.json()

        access_token = data["access_token"]
        new_refresh_token = data.get("refresh_token", refresh_token)
        expires_in = data.get("expires_in")
        expires_at: datetime | None = None
        if expires_in:
            expires_at = datetime.now(UTC) + timedelta(seconds=expires_in)

        return ConnectorAuthResult(
            access_token=access_token,
            refresh_token=new_refresh_token,
            expires_at=expires_at,
            raw_response=data,
        )

    # ------------------------------------------------------------------
    # Sync helpers
    # ------------------------------------------------------------------

    async def _search_pages(
        self,
        access_token: str,
        *,
        filter_value: str = "page",
        start_cursor: str | None = None,
        last_edited_time: str | None = None,
    ) -> dict[str, Any]:
        """Call POST /v1/search with pagination and optional time filter."""
        body: dict[str, Any] = {
            "page_size": NOTION_PAGE_SIZE,
            "filter": {"value": filter_value, "property": "object"},
        }
        if start_cursor:
            body["start_cursor"] = start_cursor
        if last_edited_time:
            body["filter"] = {
                "value": "page",
                "property": "object",
                "timestamp": "last_edited_time",
                "property_value": last_edited_time,
            }
            body["sort"] = {
                "direction": "ascending",
                "timestamp": "last_edited_time",
            }

        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{NOTION_API_BASE}/search",
                headers=_notion_headers(access_token),
                json=body,
            )
            if response.status_code == 429:
                raise NotionAPIError(
                    status_code=429,
                    message="Rate limited by Notion API",
                    code="rate_limited",
                )
            response.raise_for_status()
            return response.json()

    async def _fetch_page_blocks(self, access_token: str, page_id: str) -> list[dict[str, Any]]:
        """Fetch all content blocks for a page via GET /v1/blocks/{page_id}/children."""
        all_blocks: list[dict[str, Any]] = []
        start_cursor: str | None = None

        while True:
            params: dict[str, str | int] = {"page_size": NOTION_PAGE_SIZE}
            if start_cursor:
                params["start_cursor"] = start_cursor

            async with httpx.AsyncClient() as client:
                response = await client.get(
                    f"{NOTION_API_BASE}/blocks/{page_id}/children",
                    headers=_notion_headers(access_token),
                    params=params,
                )
                if response.status_code == 429:
                    raise NotionAPIError(
                        status_code=429,
                        message="Rate limited by Notion API",
                        code="rate_limited",
                    )
                response.raise_for_status()
                data = response.json()

            all_blocks.extend(data.get("results", []))

            if data.get("has_more") and data.get("next_cursor"):
                start_cursor = data["next_cursor"]
            else:
                break

        return all_blocks

    def _page_to_document(self, page: dict[str, Any], content: str = "") -> ConnectorDocument:
        """Convert a Notion page dict into a ConnectorDocument."""
        properties = page.get("properties", {})
        title = _extract_title(properties)
        author_name, author_email = _extract_author(page)
        external_id = page["id"]
        external_url = page.get("url")

        source_created_at = _parse_notion_timestamp(page.get("created_time"))
        source_updated_at = _parse_notion_timestamp(page.get("last_edited_time"))

        metadata: dict[str, Any] = {
            "notion_url": external_url,
            "archived": page.get("archived", False),
            "public": page.get("public_url") is not None,
            "properties": properties,
        }
        if page.get("parent"):
            metadata["parent"] = page["parent"]

        return ConnectorDocument(
            external_id=external_id,
            title=title,
            content=content,
            content_type="markdown",
            external_url=external_url,
            author_name=author_name,
            author_email=author_email,
            source_created_at=source_created_at,
            source_updated_at=source_updated_at,
            metadata=metadata,
        )

    # ------------------------------------------------------------------
    # Full sync
    # ------------------------------------------------------------------

    @retry(
        retry=retry_if_exception_type((httpx.HTTPError, NotionAPIError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def full_sync(self, access_token: str) -> SyncResult:
        """Fetch all pages from the Notion workspace.

        Iterates through all pages via cursor-based pagination on /v1/search,
        then fetches content blocks for each page.
        """
        result = SyncResult()
        documents: list[ConnectorDocument] = []
        start_cursor: str | None = None

        while True:
            search_data = await self._search_pages(access_token, start_cursor=start_cursor)
            pages = search_data.get("results", [])

            for page in pages:
                try:
                    page_id = page["id"]
                    blocks = await self._fetch_page_blocks(access_token, page_id)
                    content = _blocks_to_markdown(blocks)
                    doc = self._page_to_document(page, content)
                    documents.append(doc)
                    result.items_processed += 1
                except Exception as exc:
                    logger.warning("Failed to process Notion page %s: %s", page.get("id"), exc)
                    result.items_failed += 1
                    if result.errors is None:
                        result.errors = []
                    result.errors.append(f"Page {page.get('id')}: {exc}")

            result.items_found += len(pages)

            if search_data.get("has_more") and search_data.get("next_cursor"):
                start_cursor = search_data["next_cursor"]
            else:
                break

        # Store documents on the result for downstream processing
        result.documents = documents

        if documents:
            latest = max(
                (d.source_updated_at for d in documents if d.source_updated_at),
                default=None,
            )
            if latest:
                result.new_watermark = latest.isoformat()

        return result

    # ------------------------------------------------------------------
    # Incremental sync
    # ------------------------------------------------------------------

    @retry(
        retry=retry_if_exception_type((httpx.HTTPError, NotionAPIError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def incremental_sync(self, access_token: str, watermark: str | None) -> SyncResult:
        """Fetch pages changed since the watermark.

        Uses last_edited_time filter on /v1/search to retrieve only modified pages.
        """
        result = SyncResult()
        documents: list[ConnectorDocument] = []
        start_cursor: str | None = None

        # Notion expects ISO-8601 format for the timestamp filter
        filter_time = watermark or "1970-01-01T00:00:00Z"

        while True:
            search_data = await self._search_pages(
                access_token,
                start_cursor=start_cursor,
                last_edited_time=filter_time,
            )
            pages = search_data.get("results", [])

            for page in pages:
                try:
                    page_id = page["id"]
                    blocks = await self._fetch_page_blocks(access_token, page_id)
                    content = _blocks_to_markdown(blocks)
                    doc = self._page_to_document(page, content)
                    documents.append(doc)
                    result.items_processed += 1
                except Exception as exc:
                    logger.warning("Failed to process Notion page %s: %s", page.get("id"), exc)
                    result.items_failed += 1
                    if result.errors is None:
                        result.errors = []
                    result.errors.append(f"Page {page.get('id')}: {exc}")

            result.items_found += len(pages)

            if search_data.get("has_more") and search_data.get("next_cursor"):
                start_cursor = search_data["next_cursor"]
            else:
                break

        result.documents = documents

        if documents:
            latest = max(
                (d.source_updated_at for d in documents if d.source_updated_at),
                default=None,
            )
            if latest:
                result.new_watermark = latest.isoformat()

        return result

    # ------------------------------------------------------------------
    # Webhooks
    # ------------------------------------------------------------------

    def verify_webhook_signature(self, payload: bytes, signature: str, secret: str) -> bool:
        """Verify the HMAC-SHA256 signature on an incoming Notion webhook.

        Notion sends the signature in the ``Notion-Webhook-Signature`` header
        as a hex-encoded HMAC-SHA256 digest of the raw request body.
        """
        expected = hmac.new(
            secret.encode("utf-8"),
            payload,
            hashlib.sha256,
        ).hexdigest()
        return secrets.compare_digest(expected, signature)

    async def process_webhook(self, payload: dict[str, Any], headers: dict[str, str]) -> SyncResult:
        """Process a Notion webhook event.

        Handles page.created, page.content_updated, and page.deleted events.
        For created/updated events, records the page_id for later fetching.
        For deleted events, records the deletion.
        """
        result = SyncResult()
        event_type = payload.get("type", "")
        event = payload.get("event", {})

        if not event:
            result.errors = ["Webhook payload missing 'event' field"]
            result.items_failed = 1
            return result

        page_id = event.get("id")
        if not page_id:
            result.errors = ["Webhook event missing page id"]
            result.items_failed = 1
            return result

        match event_type:
            case "page.created" | "page.content_updated":
                result.items_found = 1
                result.items_processed = 1
                result._webhook_page_id = page_id  # type: ignore[attr-defined]
                result._webhook_action = event_type.split(".")[-1]  # type: ignore[attr-defined]
                logger.info(
                    "Notion webhook: %s for page %s",
                    event_type,
                    page_id,
                )

            case "page.deleted":
                result.items_found = 1
                result.items_failed = 1
                if result.errors is None:
                    result.errors = []
                result.errors.append(f"Page {page_id} deleted")
                result._webhook_page_id = page_id  # type: ignore[attr-defined]
                result._webhook_action = "deleted"  # type: ignore[attr-defined]
                logger.info("Notion webhook: page.deleted for page %s", page_id)

            case _:
                logger.debug("Ignoring unknown Notion webhook event: %s", event_type)
                result.items_found = 0

        return result

    # ------------------------------------------------------------------
    # Utility
    # ------------------------------------------------------------------

    @property
    def connector_type(self) -> str:
        """Return the connector type identifier."""
        return "notion"

    @property
    def rate_limit_config(self) -> dict[str, Any]:
        """Return rate limit configuration.

        Notion allows 3 requests/second on average with bursts up to 6.
        """
        return {
            "requests_per_second": NOTION_RATE_LIMIT_RPS,
            "burst_limit": NOTION_BURST_LIMIT,
            "max_retries": 3,
            "backoff_base": 2,
        }

    @staticmethod
    def default_config() -> dict[str, Any]:
        """Return default Notion connector configuration."""
        return {
            "api_version": "2022-06-28",
            "page_size": NOTION_PAGE_SIZE,
            "sync_content": True,
            "exclude_archived": True,
        }
