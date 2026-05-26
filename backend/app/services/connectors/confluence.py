"""Confluence connector implementation.

Handles OAuth 2.0 (3LO), full/incremental sync, webhook processing,
and content extraction for Atlassian Confluence Cloud via the REST API.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import logging
import re
import secrets
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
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

CONFLUENCE_AUTH_BASE = "https://auth.atlassian.com"
CONFLUENCE_API_BASE = "https://api.atlassian.com"
CONFLUENCE_OAUTH_SCOPES = "read:confluence-content.all read:confluence-space.summary offline_access"
CONFLUENCE_RATE_LIMIT_POINTS_PER_HOUR = 1000
CONFLUENCE_PAGE_SIZE = 50

# Atlassian Connect JWT algorithm for webhook verification
ATLASSIAN_JWT_ALGORITHM = "HS256"


class ConfluenceAPIError(Exception):
    """Raised when the Confluence API returns an error."""

    def __init__(self, status_code: int, message: str, code: str | None = None) -> None:
        self.status_code = status_code
        self.message = message
        self.code = code
        super().__init__(f"Confluence API error {status_code}: {message}")


def _confluence_headers(access_token: str) -> dict[str, str]:
    """Build standard Confluence API request headers."""
    return {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def _parse_confluence_timestamp(ts: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp from Confluence into a timezone-aware datetime."""
    if ts is None:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


def _datetime_to_iso(dt: datetime) -> str:
    """Convert a UTC datetime to an ISO-8601 string for API queries."""
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "+00:00"


# ------------------------------------------------------------------
# HTML-to-Markdown conversion
# ------------------------------------------------------------------


class _HTMLToMarkdownParser(HTMLParser):
    """Convert Confluence HTML storage format to markdown.

    Handles the most common Confluence HTML elements: headings,
    paragraphs, lists, tables, code blocks, links, images, bold,
    italic, strikethrough, line breaks, and horizontal rules.
    """

    def __init__(self) -> None:
        super().__init__()
        self._output: list[str] = []
        self._in_code = False
        self._in_pre = False
        self._in_li = False
        self._in_table_cell = False
        self._list_stack: list[str] = []  # "ul" or "ol"
        self._list_counter: list[int] = []
        self._link_href: str | None = None
        self._link_text: list[str] = []
        self._skip_depth = 0  # depth inside elements whose content we skip

    # -- helpers --

    def _flush_text(self) -> None:
        text = "".join(self._current_text)
        self._current_text = []
        if text:
            if self._in_pre or self._in_li or self._in_table_cell:
                self._output.append(text)
            elif self._link_href is not None:
                self._link_text.append(text)
            else:
                self._output.append(text)

    def _emit(self, text: str) -> None:
        self._output.append(text)

    # -- tag handlers --

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._skip_depth > 0:
            self._skip_depth += 1
            return

        attr_map = dict(attrs)

        match tag:
            case "h1":
                self._flush_text()
                self._emit("\n# ")
            case "h2":
                self._flush_text()
                self._emit("\n## ")
            case "h3":
                self._flush_text()
                self._emit("\n### ")
            case "h4":
                self._flush_text()
                self._emit("\n#### ")
            case "h5":
                self._flush_text()
                self._emit("\n##### ")
            case "h6":
                self._flush_text()
                self._emit("\n###### ")
            case "p":
                self._flush_text()
                self._emit("\n\n")
            case "br":
                self._flush_text()
                self._emit("\n")
            case "hr":
                self._flush_text()
                self._emit("\n\n---\n\n")
            case "strong" | "b":
                self._flush_text()
                self._emit("**")
            case "em" | "i":
                self._flush_text()
                self._emit("*")
            case "del" | "s" | "strike":
                self._flush_text()
                self._emit("~~")
            case "code":
                self._flush_text()
                self._in_code = True
                self._emit("`")
            case "pre":
                self._flush_text()
                self._in_pre = True
                self._emit("\n```\n")
            case "a":
                self._flush_text()
                self._link_href = attr_map.get("href", "")
                self._link_text = []
            case "img":
                self._flush_text()
                src = attr_map.get("src", "")
                alt = attr_map.get("alt", "") or attr_map.get("title", "") or "image"
                self._emit(f"\n![{alt}]({src})\n")
            case "ul":
                self._flush_text()
                self._list_stack.append("ul")
                self._list_counter.append(0)
                self._emit("\n")
            case "ol":
                self._flush_text()
                self._list_stack.append("ol")
                self._list_counter.append(0)
                self._emit("\n")
            case "li":
                self._flush_text()
                self._in_li = True
                if self._list_stack:
                    indent = "  " * (len(self._list_stack) - 1)
                    if self._list_stack[-1] == "ul":
                        self._emit(f"{indent}- ")
                    else:
                        self._list_counter[-1] += 1
                        self._emit(f"{indent}{self._list_counter[-1]}. ")
            case "table":
                self._flush_text()
                self._emit("\n\n")
            case "thead":
                self._flush_text()
            case "tbody":
                self._flush_text()
            case "tr":
                self._flush_text()
                self._emit("|")
            case "th" | "td":
                self._flush_text()
                self._in_table_cell = True
                self._emit(" ")
            case "blockquote":
                self._flush_text()
                self._emit("\n> ")
            case "ac:link" | "ri:page" | "ri:attachment" | "ac:emoticon" | "ac:mention":
                # Confluence-specific macros — skip inner content
                self._skip_depth = 1
            case _:
                pass

    def handle_endtag(self, tag: str) -> None:
        if self._skip_depth > 0:
            self._skip_depth -= 1
            return

        match tag:
            case "h1" | "h2" | "h3" | "h4" | "h5" | "h6":
                self._flush_text()
                self._emit("\n")
            case "p":
                self._flush_text()
            case "br":
                pass
            case "strong" | "b":
                self._flush_text()
                self._emit("**")
            case "em" | "i":
                self._flush_text()
                self._emit("*")
            case "del" | "s" | "strike":
                self._flush_text()
                self._emit("~~")
            case "code":
                self._flush_text()
                self._in_code = False
                self._emit("`")
            case "pre":
                self._flush_text()
                self._in_pre = False
                self._emit("\n```\n")
            case "a":
                self._flush_text()
                href = self._link_href or ""
                text = "".join(self._link_text).strip()
                if text:
                    self._emit(f"[{text}]({href})")
                self._link_href = None
                self._link_text = []
            case "ul" | "ol":
                self._flush_text()
                if self._list_stack:
                    self._list_stack.pop()
                    self._list_counter.pop()
                self._emit("\n")
            case "li":
                self._flush_text()
                self._in_li = False
                self._emit("\n")
            case "table":
                self._flush_text()
                self._emit("\n")
            case "thead":
                self._flush_text()
            case "tbody":
                self._flush_text()
            case "tr":
                self._flush_text()
                self._emit("\n")
            case "th":
                self._flush_text()
                self._in_table_cell = False
                self._emit(" |")
            case "td":
                self._flush_text()
                self._in_table_cell = False
                self._emit(" |")
            case "blockquote":
                self._flush_text()
                self._emit("\n")
            case _:
                pass

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_pre or self._in_code:
            self._current_text.append(data)
        else:
            # Collapse whitespace outside of pre/code
            cleaned = re.sub(r"\s+", " ", data)
            if cleaned:
                self._current_text.append(cleaned)

    def handle_entityref(self, name: str) -> None:
        if self._skip_depth > 0:
            return
        char = html.unescape(f"&{name};")
        self._current_text.append(char)

    def handle_charref(self, name: str) -> None:
        if self._skip_depth > 0:
            return
        char = html.unescape(f"&#{name};")
        self._current_text.append(char)

    def get_markdown(self) -> str:
        """Return the accumulated markdown output."""
        self._flush_text()
        raw = "".join(self._output)
        # Clean up excessive blank lines
        raw = re.sub(r"\n{3,}", "\n\n", raw)
        return raw.strip()

    @property
    def _current_text(self) -> list[str]:
        if not hasattr(self, "_current_text_buf"):
            self._current_text_buf: list[str] = []
        return self._current_text_buf

    @_current_text.setter
    def _current_text(self, value: list[str]) -> None:
        self._current_text_buf = value


def _html_to_markdown(html_content: str) -> str:
    """Convert Confluence HTML storage format to markdown."""
    parser = _HTMLToMarkdownParser()
    parser.feed(html_content)
    return parser.get_markdown()


class ConfluenceConnector(BaseConnector):
    """Confluence Cloud connector.

    Syncs pages and their content from Confluence Cloud spaces into
    normalized ConnectorDocument objects using OAuth 2.0 (3LO).
    """

    def __init__(self, connector_id: UUID, organization_id: UUID, config: dict[str, Any]) -> None:
        super().__init__(connector_id, organization_id, config)
        self._client_id: str = config.get("client_id") or settings.CONFLUENCE_CLIENT_ID
        self._client_secret: str = config.get("client_secret") or settings.CONFLUENCE_CLIENT_SECRET
        self._cloud_id: str | None = config.get("cloud_id")

    # ------------------------------------------------------------------
    # OAuth
    # ------------------------------------------------------------------

    def get_authorization_url(self, redirect_uri: str, state: str) -> str:
        """Generate the Atlassian OAuth 2.0 (3LO) authorization URL."""
        params = httpx.QueryParams(
            {
                "audience": "api.atlassian.com",
                "client_id": self._client_id,
                "redirect_uri": redirect_uri,
                "scope": CONFLUENCE_OAUTH_SCOPES,
                "response_type": "code",
                "prompt": "consent",
                "state": state,
            }
        )
        return f"{CONFLUENCE_AUTH_BASE}/authorize?{params}"

    @retry(
        retry=retry_if_exception_type((httpx.HTTPError, ConfluenceAPIError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def exchange_code(self, code: str, redirect_uri: str) -> ConnectorAuthResult:
        """Exchange an authorization code for access/refresh tokens."""
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{CONFLUENCE_AUTH_BASE}/oauth/token",
                json={
                    "grant_type": "authorization_code",
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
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
        retry=retry_if_exception_type((httpx.HTTPError, ConfluenceAPIError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def refresh_access_token(self, refresh_token: str) -> ConnectorAuthResult:
        """Refresh an expired access token using the refresh token."""
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{CONFLUENCE_AUTH_BASE}/oauth/token",
                json={
                    "grant_type": "refresh_token",
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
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
    # Cloud ID discovery
    # ------------------------------------------------------------------

    @retry(
        retry=retry_if_exception_type((httpx.HTTPError, ConfluenceAPIError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def _discover_cloud_id(self, access_token: str) -> str:
        """Discover the Confluence Cloud ID from accessible resources.

        GET /oauth/token/accessible-resources returns a list of resources
        the token has access to. Each resource has an id (the cloud_id),
        name, and url.
        """
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{CONFLUENCE_API_BASE}/oauth/token/accessible-resources",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            response.raise_for_status()
            resources: list[dict[str, Any]] = response.json()

        if not resources:
            raise ConfluenceAPIError(
                status_code=403,
                message="No accessible Confluence resources found for this token",
                code="no_resources",
            )

        # Use the first accessible resource (typically the org's primary site)
        cloud_id = resources[0]["id"]
        self._cloud_id = cloud_id
        self.config["cloud_id"] = cloud_id
        logger.info("Discovered Confluence cloud_id: %s", cloud_id)
        return cloud_id

    def _api_base_url(self, cloud_id: str) -> str:
        """Build the Confluence REST API base URL for a given cloud ID."""
        return f"{CONFLUENCE_API_BASE}/ex/confluence/{cloud_id}/rest/api"

    # ------------------------------------------------------------------
    # Sync helpers
    # ------------------------------------------------------------------

    async def _fetch_pages(
        self,
        access_token: str,
        cloud_id: str,
        *,
        start: int = 0,
        limit: int = CONFLUENCE_PAGE_SIZE,
        cql: str | None = None,
        expand: str = "version,space",
    ) -> dict[str, Any]:
        """Fetch pages from Confluence with offset pagination.

        When expand includes body.storage, Confluence limits the response
        body size. For large pages, fetch body separately.
        """
        params: dict[str, str | int] = {
            "type": "page",
            "start": start,
            "limit": limit,
            "expand": expand,
        }
        if cql:
            params["cql"] = cql

        api_url = self._api_base_url(cloud_id)
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{api_url}/content",
                headers=_confluence_headers(access_token),
                params=params,
            )
            if response.status_code == 429:
                retry_after = int(response.headers.get("Retry-After", 30))
                raise ConfluenceAPIError(
                    status_code=429,
                    message=f"Rate limited by Confluence API. Retry after {retry_after}s",
                    code="rate_limited",
                )
            response.raise_for_status()
            return response.json()

    async def _fetch_page_body(
        self,
        access_token: str,
        cloud_id: str,
        page_id: str,
    ) -> str:
        """Fetch the body.storage content for a single page.

        Confluence limits body expansion to 50 items per request, so
        fetching body separately per page avoids truncation.
        """
        api_url = self._api_base_url(cloud_id)
        async with httpx.AsyncClient() as client:
            response = await client.get(
                f"{api_url}/content/{page_id}",
                headers=_confluence_headers(access_token),
                params={"expand": "body.storage", "status": "current"},
            )
            if response.status_code == 429:
                raise ConfluenceAPIError(
                    status_code=429,
                    message="Rate limited by Confluence API",
                    code="rate_limited",
                )
            response.raise_for_status()
            data = response.json()

        body_storage = data.get("body", {}).get("storage", {})
        return body_storage.get("value", "")

    async def _fetch_all_pages_with_bodies(
        self,
        access_token: str,
        cloud_id: str,
        *,
        cql: str | None = None,
    ) -> list[dict[str, Any]]:
        """Iterate through all pages, fetching body content separately.

        Returns a list of page dicts with an added '_body_html' key.
        """
        all_pages: list[dict[str, Any]] = []
        start = 0

        while True:
            data = await self._fetch_pages(
                access_token,
                cloud_id,
                start=start,
                cql=cql,
                expand="version,space",  # no body here
            )
            results = data.get("results", [])

            for page in results:
                page_id = page["id"]
                try:
                    body_html = await self._fetch_page_body(access_token, cloud_id, page_id)
                    page["_body_html"] = body_html
                except Exception as exc:
                    logger.warning("Failed to fetch body for page %s: %s", page_id, exc)
                    page["_body_html"] = ""

                all_pages.append(page)

            size = data.get("size", 0)
            start += size
            if start >= data.get("totalSize", 0) or size == 0:
                break

        return all_pages

    def _page_to_document(self, page: dict[str, Any], cloud_id: str) -> ConnectorDocument:
        """Convert a Confluence page dict into a ConnectorDocument."""
        page_id = page["id"]
        title = page.get("title", "Untitled")
        space = page.get("space", {})
        space_key = space.get("key", "")
        space_name = space.get("name", "")

        # Build external URL
        webui = space.get("_expandable", {}).get("webui", "")
        if webui:
            external_url = f"https://{space_name}.atlassian.net{webui}"
        else:
            external_url = (
                f"https://api.atlassian.com/ex/confluence/{cloud_id}/rest/api/content/{page_id}"
            )

        # Author info
        version = page.get("version", {})
        author_info = version.get("by", {})
        author_name = author_info.get("displayName") or author_info.get("username")
        author_email = author_info.get("email")

        # Timestamps
        source_created_at = _parse_confluence_timestamp(page.get("created"))
        source_updated_at = _parse_confluence_timestamp(version.get("when") or page.get("updated"))

        # Convert HTML body to markdown
        body_html = page.get("_body_html", "")
        content = _html_to_markdown(body_html) if body_html else ""

        metadata: dict[str, Any] = {
            "confluence_url": external_url,
            "space_key": space_key,
            "space_name": space_name,
            "page_id": page_id,
            "version_number": version.get("number"),
            "status": page.get("status", "current"),
        }
        if page.get("ancestors"):
            metadata["ancestors"] = [
                {"id": a.get("id"), "title": a.get("title")} for a in page["ancestors"]
            ]

        return ConnectorDocument(
            external_id=page_id,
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
        retry=retry_if_exception_type((httpx.HTTPError, ConfluenceAPIError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def full_sync(self, access_token: str) -> SyncResult:
        """Fetch all pages from Confluence Cloud.

        Iterates through all pages via offset-based pagination, fetching
        body content separately for each page to avoid the 50-item
        body expansion limit.
        """
        result = SyncResult()
        documents: list[ConnectorDocument] = []

        # Discover or retrieve cloud ID
        cloud_id = self._cloud_id or await self._discover_cloud_id(access_token)

        try:
            pages = await self._fetch_all_pages_with_bodies(access_token, cloud_id)
            result.items_found = len(pages)

            for page in pages:
                try:
                    doc = self._page_to_document(page, cloud_id)
                    documents.append(doc)
                    result.items_processed += 1
                except Exception as exc:
                    logger.warning(
                        "Failed to process Confluence page %s: %s",
                        page.get("id"),
                        exc,
                    )
                    result.items_failed += 1
                    if result.errors is None:
                        result.errors = []
                    result.errors.append(f"Page {page.get('id')}: {exc}")

        except ConfluenceAPIError as exc:
            logger.error("Confluence full_sync API error: %s", exc)
            if result.errors is None:
                result.errors = []
            result.errors.append(str(exc))

        # Attach documents for downstream processing
        result.documents = documents

        # Compute new watermark from latest modified date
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
        retry=retry_if_exception_type((httpx.HTTPError, ConfluenceAPIError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def incremental_sync(self, access_token: str, watermark: str | None) -> SyncResult:
        """Fetch pages changed since the watermark using CQL.

        Uses CQL query: type=page AND lastmodified>=<watermark>
        to retrieve only modified pages.
        """
        result = SyncResult()
        documents: list[ConnectorDocument] = []

        cloud_id = self._cloud_id or await self._discover_cloud_id(access_token)

        # Build CQL query for delta sync
        if watermark:
            try:
                watermark_dt = datetime.fromisoformat(watermark)
                cql = f"type=page AND lastmodified>='{_datetime_to_iso(watermark_dt)}'"
            except (ValueError, TypeError):
                cql = "type=page AND lastmodified>=-7d"
        else:
            # No watermark — fall back to last 7 days
            cql = "type=page AND lastmodified>=-7d"

        try:
            pages = await self._fetch_all_pages_with_bodies(access_token, cloud_id, cql=cql)
            result.items_found = len(pages)

            for page in pages:
                try:
                    doc = self._page_to_document(page, cloud_id)
                    documents.append(doc)
                    result.items_processed += 1
                except Exception as exc:
                    logger.warning(
                        "Failed to process Confluence page %s: %s",
                        page.get("id"),
                        exc,
                    )
                    result.items_failed += 1
                    if result.errors is None:
                        result.errors = []
                    result.errors.append(f"Page {page.get('id')}: {exc}")

        except ConfluenceAPIError as exc:
            logger.error("Confluence incremental_sync API error: %s", exc)
            if result.errors is None:
                result.errors = []
            result.errors.append(str(exc))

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
        """Verify the Atlassian Connect JWT signature on an incoming webhook.

        Atlassian Connect webhooks use JWT tokens signed with the shared
        secret. The signature is passed in the Authorization header as
        a JWT bearer token.

        For simple HMAC-based webhook verification (alternative flow),
        this also supports HMAC-SHA256 with hex-encoded signature.
        """
        # Try JWT-style verification first (signature is a JWT token)
        if signature.startswith("JWT ") or "." in signature:
            return self._verify_jwt_signature(signature, secret)

        # Fall back to HMAC-SHA256 hex signature
        return self._verify_hmac_signature(payload, signature, secret)

    def _verify_jwt_signature(self, token: str, secret: str) -> bool:
        """Verify an Atlassian Connect JWT token signature.

        The JWT is signed with HS256 using the shared secret from the
        Atlassian Connect descriptor.
        """
        try:
            # Strip "JWT " prefix if present
            jwt_token = token
            if jwt_token.startswith("JWT "):
                jwt_token = jwt_token[4:]

            parts = jwt_token.split(".")
            if len(parts) != 3:
                return False

            header_b64, payload_b64, signature_b64 = parts

            # Verify algorithm in header
            header_bytes = base64.urlsafe_b64decode(header_b64 + "==")
            header = json.loads(header_bytes)
            if header.get("alg") != ATLASSIAN_JWT_ALGORITHM:
                logger.warning(
                    "Confluence webhook JWT algorithm mismatch: expected %s, got %s",
                    ATLASSIAN_JWT_ALGORITHM,
                    header.get("alg"),
                )
                return False

            # Compute expected signature
            signing_input = f"{header_b64}.{payload_b64}".encode()
            expected_sig = hmac.new(
                secret.encode("utf-8"),
                signing_input,
                hashlib.sha256,
            ).digest()

            # Decode the provided signature
            provided_sig = base64.urlsafe_b64decode(signature_b64 + "==")

            return secrets.compare_digest(expected_sig, provided_sig)

        except Exception as exc:
            logger.warning("Confluence JWT verification failed: %s", exc)
            return False

    def _verify_hmac_signature(self, payload: bytes, signature: str, secret: str) -> bool:
        """Verify HMAC-SHA256 hex-encoded signature (fallback)."""
        try:
            expected = hmac.new(
                secret.encode("utf-8"),
                payload,
                hashlib.sha256,
            ).hexdigest()
            return secrets.compare_digest(expected, signature)
        except Exception:
            return False

    async def process_webhook(self, payload: dict[str, Any], headers: dict[str, str]) -> SyncResult:
        """Process an incoming Confluence webhook event.

        Confluence webhooks contain event type and entity information.
        Supported events: page_created, page_updated, page_removed,
        page_moved, page_trashed, page_restored.
        """
        result = SyncResult()
        event_type = payload.get("event", "")
        entity = payload.get("entity", {})

        if not entity:
            result.errors = ["Webhook payload missing 'entity' field"]
            result.items_failed = 1
            return result

        page_id = entity.get("id")
        if not page_id:
            result.errors = ["Webhook event missing page id"]
            result.items_failed = 1
            return result

        match event_type:
            case "page_created" | "page_updated":
                result.items_found = 1
                result.items_processed = 1
                result._webhook_page_id = page_id  # type: ignore[attr-defined]
                result._webhook_action = event_type.split("_")[-1]  # type: ignore[attr-defined]
                logger.info(
                    "Confluence webhook: %s for page %s",
                    event_type,
                    page_id,
                )

            case "page_removed" | "page_trashed":
                result.items_found = 1
                result.items_failed = 1
                if result.errors is None:
                    result.errors = []
                result.errors.append(f"Page {page_id} removed/trashed")
                result._webhook_page_id = page_id  # type: ignore[attr-defined]
                result._webhook_action = "deleted"  # type: ignore[attr-defined]
                logger.info("Confluence webhook: %s for page %s", event_type, page_id)

            case "page_moved":
                result.items_found = 1
                result.items_processed = 1
                result._webhook_page_id = page_id  # type: ignore[attr-defined]
                result._webhook_action = "moved"  # type: ignore[attr-defined]
                logger.info("Confluence webhook: page_moved for page %s", page_id)

            case "page_restored":
                result.items_found = 1
                result.items_processed = 1
                result._webhook_page_id = page_id  # type: ignore[attr-defined]
                result._webhook_action = "restored"  # type: ignore[attr-defined]
                logger.info("Confluence webhook: page_restored for page %s", page_id)

            case _:
                logger.debug("Ignoring unknown Confluence webhook event: %s", event_type)
                result.items_found = 0

        return result

    # ------------------------------------------------------------------
    # Utility
    # ------------------------------------------------------------------

    @property
    def connector_type(self) -> str:
        """Return the connector type identifier."""
        return "confluence"

    @property
    def rate_limit_config(self) -> dict[str, Any]:
        """Return rate limit configuration for Confluence Cloud API.

        Confluence Cloud uses a points-per-hour rate limiting model.
        The x-ratelimit headers indicate remaining points and reset time.
        """
        return {
            "points_per_hour": CONFLUENCE_RATE_LIMIT_POINTS_PER_HOUR,
            "max_retries": 3,
            "backoff_base": 2,
            "retry_on_status": [429],
            "check_headers": ["x-ratelimit-remaining", "x-ratelimit-reset"],
        }

    @staticmethod
    def default_config() -> dict[str, Any]:
        """Return default Confluence connector configuration."""
        return {
            "oauth_scopes": CONFLUENCE_OAUTH_SCOPES,
            "page_size": CONFLUENCE_PAGE_SIZE,
            "sync_content": True,
            "exclude_archived": True,
            "content_format": "storage",  # storage | view | export_view
            "max_body_size_kb": 512,  # skip pages with body larger than this
        }
