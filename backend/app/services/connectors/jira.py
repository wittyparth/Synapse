"""Jira connector — OAuth 2.0 (3LO), sync, and webhook processing.

Handles:
- OAuth 2.0 (3LO) authorization via auth.atlassian.com
- Cloud ID discovery for multi-cloud-account support
- Full sync of Jira issues via JQL search
- Incremental sync using updated>= watermark
- Webhook event processing (issue_created, issue_updated)
- Atlassian Connect JWT webhook signature verification
- Content extraction: summary + description + comments → markdown
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.core.config import settings
from app.core.exceptions import AuthenticationError, ExternalServiceError, ValidationError
from app.services.connectors.base import (
    BaseConnector,
    ConnectorAuthResult,
    ConnectorDocument,
    SyncResult,
)

logger = logging.getLogger(__name__)

# --- Constants ---

ATLASSIAN_AUTH_URL = "https://auth.atlassian.com/authorize"
ATLASSIAN_TOKEN_URL = "https://auth.atlassian.com/oauth/token"
ATLASSIAN_RESOURCES_URL = "https://api.atlassian.com/oauth/token/accessible-resources"
ATLASSIAN_API_BASE = "https://api.atlassian.com/ex/jira"

JIRA_OAUTH_SCOPES = "read:jira-work offline_access"

# Jira API pagination: max 100 per page
JIRA_MAX_RESULTS = 100

# Jira search API hard limit: 10,000 results. Beyond this we partition by date.
JIRA_MAX_RESULT_WINDOW = 10_000

# Default JQL fields to fetch for each issue
JIRA_DEFAULT_FIELDS = "summary,description,created,updated,assignee,status,priority,comment"

# Rate limit config: Jira Cloud uses hourly quota with Retry-After header
DEFAULT_RATE_LIMIT: dict[str, Any] = {
    "requests_per_second": 2.0,
    "max_retries": 4,
    "backoff_base": 2.0,
}

# Webhook events we handle
SUPPORTED_WEBHOOK_EVENTS: set[str] = {
    "jira:issue_created",
    "jira:issue_updated",
}


# --- Helpers ---


def _parse_iso_timestamp(ts: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp from Jira into a timezone-aware datetime."""
    if ts is None:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


def _strip_html(html: str) -> str:
    """Very lightweight HTML-to-text strip for Jira description fields.

    Jira descriptions may come back as ADF (Atlassian Document Format) or
    rendered HTML. This handles the HTML fallback. For ADF, the caller
    should use _adf_to_markdown instead.
    """
    text = re.sub(r"<br\s*/?>", "\n", html)
    text = re.sub(r"<[^>]+>", "", text)
    return text.strip()


def _adf_to_markdown(adf: dict[str, Any]) -> str:
    """Convert Atlassian Document Format (ADF) to markdown.

    ADF is a JSON structure with a `type` and `content` array.
    Handles common node types: heading, paragraph, bulletList, orderedList,
    codeBlock, blockquote, table, hardBreak, text, inlineCode, strong, em, link.
    """
    if not isinstance(adf, dict):
        return str(adf)

    node_type = adf.get("type", "")
    content = adf.get("content", [])
    attrs = adf.get("attrs", {})

    match node_type:
        case "doc":
            return _render_children(content)
        case "heading":
            level = attrs.get("level", 1)
            prefix = "#" * level
            text = _render_children(content)
            return f"{prefix} {text}"
        case "paragraph":
            text = _render_children(content)
            return text
        case "bulletList":
            items: list[str] = []
            for child in content:
                if child.get("type") == "listItem":
                    item_text = _render_children(child.get("content", []))
                    items.append(f"- {item_text}")
            return "\n".join(items)
        case "orderedList":
            items = []
            for idx, child in enumerate(content, 1):
                if child.get("type") == "listItem":
                    item_text = _render_children(child.get("content", []))
                    items.append(f"{idx}. {item_text}")
            return "\n".join(items)
        case "codeBlock":
            lang = attrs.get("language", "")
            code = _render_children(content)
            return f"```{lang}\n{code}\n```"
        case "blockquote":
            text = _render_children(content)
            return "\n".join(f"> {line}" for line in text.split("\n"))
        case "table":
            rows: list[str] = []
            for row in content:
                if row.get("type") == "tableRow":
                    cells: list[str] = []
                    for cell in row.get("content", []):
                        cell_text = _render_children(cell.get("content", []))
                        cells.append(cell_text)
                    rows.append("| " + " | ".join(cells) + " |")
            return "\n".join(rows)
        case "horizontalRule":
            return "---"
        case "mediaSingle":
            # Skip embedded media — we don't have the binary
            return ""
        case _:
            return _render_children(content)


def _render_children(content: list[dict[str, Any]]) -> str:
    """Render a list of ADF child nodes to a string."""
    parts: list[str] = []
    for child in content:
        node_type = child.get("type", "")
        match node_type:
            case "text":
                text = child.get("text", "")
                marks = child.get("marks", [])
                for mark in marks:
                    match mark.get("type"):
                        case "strong":
                            text = f"**{text}**"
                        case "em":
                            text = f"*{text}*"
                        case "code":
                            text = f"`{text}`"
                        case "link":
                            href = mark.get("attrs", {}).get("href", "")
                            text = f"[{text}]({href})"
                parts.append(text)
            case "inlineCode":
                parts.append(f"`{child.get('text', '')}`")
            case "hardBreak":
                parts.append("\n")
            case "mention":
                # @mention — render as display name
                display = child.get("attrs", {}).get("text", "")
                parts.append(f"@{display}")
            case _:
                # Nested block-level nodes inside inline context
                inner = _adf_to_markdown(child)
                if inner:
                    parts.append(inner)
    return "".join(parts)


def _extract_description(field_value: Any) -> str:
    """Extract description text from a Jira issue field.

    Jira v3 API returns description as either:
    - ADF (Atlassian Document Format) dict with type='doc'
    - Rendered HTML string
    - None
    """
    if field_value is None:
        return ""
    if isinstance(field_value, dict):
        return _adf_to_markdown(field_value)
    if isinstance(field_value, str):
        if field_value.startswith("<"):
            return _strip_html(field_value)
        return field_value
    return str(field_value)


def _issue_to_document(
    issue: dict[str, Any],
    cloud_id: str,
    project_key: str,
) -> ConnectorDocument:
    """Convert a Jira issue API response to a ConnectorDocument."""
    fields = issue.get("fields", {})
    key = issue.get("key", "")
    issue_id = issue.get("id", "")
    title = fields.get("summary", "Untitled Issue") or "Untitled Issue"

    # Description
    description = _extract_description(fields.get("description"))

    # Comments
    comments_data = fields.get("comment", {})
    comments = comments_data.get("comments", []) if isinstance(comments_data, dict) else []

    # Build markdown content
    content_parts: list[str] = [
        f"# {title}",
        f"**Key:** {key}",
    ]

    # Status
    status = fields.get("status", {})
    if status:
        status_name = status.get("name", "")
        if status_name:
            content_parts.append(f"**Status:** {status_name}")

    # Priority
    priority = fields.get("priority", {})
    if priority:
        priority_name = priority.get("name", "")
        if priority_name:
            content_parts.append(f"**Priority:** {priority_name}")

    # Assignee
    assignee = fields.get("assignee")
    if assignee:
        assignee_name = assignee.get("displayName", "")
        if assignee_name:
            content_parts.append(f"**Assignee:** {assignee_name}")

    content_parts.append("")

    # Description body
    if description:
        content_parts.append(description)
        content_parts.append("")

    # Comments
    if comments:
        content_parts.append("---")
        content_parts.append("## Comments")
        content_parts.append("")
        for comment in comments:
            author = comment.get("author", {}).get("displayName", "anonymous")
            body = _extract_description(comment.get("body"))
            created = comment.get("created", "")
            content_parts.append(f"### {author} ({created})")
            content_parts.append("")
            if body:
                content_parts.append(body)
            content_parts.append("")

    # Author
    reporter = fields.get("reporter")
    author_name = reporter.get("displayName") if reporter else None
    author_email = reporter.get("emailAddress") if reporter else None

    created_at = _parse_iso_timestamp(fields.get("created"))
    updated_at = _parse_iso_timestamp(fields.get("updated"))

    external_url = f"https://your-domain.atlassian.net/browse/{key}"

    return ConnectorDocument(
        external_id=f"jira:{cloud_id}:{project_key}:{key}",
        title=f"[{key}] {title}",
        content="\n".join(content_parts),
        content_type="markdown",
        external_url=external_url,
        author_name=author_name,
        author_email=author_email,
        source_created_at=created_at,
        source_updated_at=updated_at,
        metadata={
            "source": "jira",
            "type": "issue",
            "cloud_id": cloud_id,
            "project_key": project_key,
            "issue_key": key,
            "issue_id": issue_id,
            "status": status.get("name") if status else None,
            "priority": priority.get("name") if priority else None,
        },
    )


class JiraConnector(BaseConnector):
    """Jira Cloud connector with OAuth 2.0 (3LO), sync, and webhook support.

    Handles:
    - OAuth 2.0 (3LO) authorization flow (auth.atlassian.com)
    - Cloud ID discovery for multi-cloud-account resolution
    - Full sync of Jira issues via JQL search with pagination
    - Incremental sync using JQL updated>= watermark
    - Date-range partitioning for projects exceeding 10,000 issues
    - Webhook event processing (jira:issue_created, jira:issue_updated)
    - Atlassian Connect JWT webhook signature verification
    """

    def __init__(self, connector_id: UUID, organization_id: UUID, config: dict[str, Any]) -> None:
        super().__init__(connector_id, organization_id, config)
        self._client_id: str = config.get("client_id") or settings.JIRA_CLIENT_ID
        self._client_secret: str = config.get("client_secret") or settings.JIRA_CLIENT_SECRET
        self._cloud_id: str | None = config.get("cloud_id")
        self._project_keys: list[str] = config.get("project_keys", [])
        self._jql_filter: str | None = config.get("jql_filter")

    # ------------------------------------------------------------------
    # OAuth
    # ------------------------------------------------------------------

    def get_authorization_url(self, redirect_uri: str, state: str) -> str:
        """Generate the Atlassian OAuth 2.0 (3LO) authorization URL.

        Args:
            redirect_uri: OAuth callback URL registered in the Atlassian app.
            state: CSRF state parameter.

        Returns:
            Full authorization URL.
        """
        params = {
            "audience": "api.atlassian.com",
            "client_id": self._client_id,
            "redirect_uri": redirect_uri,
            "scope": JIRA_OAUTH_SCOPES,
            "response_type": "code",
            "prompt": "consent",
            "state": state,
        }
        return f"{ATLASSIAN_AUTH_URL}?{urlencode(params)}"

    @retry(
        retry=retry_if_exception_type(httpx.HTTPError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def exchange_code(self, code: str, redirect_uri: str) -> ConnectorAuthResult:
        """Exchange an authorization code for access and refresh tokens.

        Args:
            code: Authorization code from Atlassian OAuth callback.
            redirect_uri: Must match the redirect_uri used in authorization.

        Returns:
            ConnectorAuthResult with access_token, refresh_token, and expires_at.

        Raises:
            AuthenticationError: If token exchange fails.
        """
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                ATLASSIAN_TOKEN_URL,
                headers={"Content-Type": "application/json"},
                json={
                    "grant_type": "authorization_code",
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
            )

        if response.status_code != 200:
            raise AuthenticationError(
                message=f"Jira token exchange failed: {response.status_code}",
                details={"response": response.text},
            )

        data = response.json()
        access_token = data.get("access_token", "")
        if not access_token:
            raise AuthenticationError(
                message="Jira token exchange returned no access_token",
                details={"response": data},
            )

        expires_at: datetime | None = None
        if "expires_in" in data:
            expires_at = datetime.now(UTC) + timedelta(seconds=int(data["expires_in"]))

        return ConnectorAuthResult(
            access_token=access_token,
            refresh_token=data.get("refresh_token"),
            expires_at=expires_at,
            raw_response=data,
        )

    @retry(
        retry=retry_if_exception_type(httpx.HTTPError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def refresh_access_token(self, refresh_token: str) -> ConnectorAuthResult:
        """Refresh an expired Atlassian access token.

        Args:
            refresh_token: Refresh token from initial authorization.

        Returns:
            ConnectorAuthResult with new access_token and refresh_token.

        Raises:
            AuthenticationError: If refresh fails.
        """
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                ATLASSIAN_TOKEN_URL,
                headers={"Content-Type": "application/json"},
                json={
                    "grant_type": "refresh_token",
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "refresh_token": refresh_token,
                },
            )

        if response.status_code != 200:
            raise AuthenticationError(
                message=f"Jira token refresh failed: {response.status_code}",
                details={"response": response.text},
            )

        data = response.json()
        access_token = data.get("access_token", "")
        if not access_token:
            raise AuthenticationError(
                message="Jira token refresh returned no access_token",
                details={"response": data},
            )

        expires_at: datetime | None = None
        if "expires_in" in data:
            expires_at = datetime.now(UTC) + timedelta(seconds=int(data["expires_in"]))

        return ConnectorAuthResult(
            access_token=access_token,
            refresh_token=data.get("refresh_token", refresh_token),
            expires_at=expires_at,
            raw_response=data,
        )

    # ------------------------------------------------------------------
    # Cloud ID Discovery
    # ------------------------------------------------------------------

    @retry(
        retry=retry_if_exception_type(httpx.HTTPError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def discover_cloud_id(self, access_token: str) -> str:
        """Discover the cloud ID for the authenticated Atlassian account.

        Queries /oauth/token/accessible-resources to list all cloud sites
        the user has access to. Returns the first cloud ID, or the one
        matching the configured project key if available.

        Args:
            access_token: Atlassian access token.

        Returns:
            Cloud ID string.

        Raises:
            ValidationError: If no accessible resources are found.
        """
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                ATLASSIAN_RESOURCES_URL,
                headers={"Authorization": f"Bearer {access_token}"},
            )

        if response.status_code != 200:
            raise ValidationError(
                message=f"Cloud ID discovery failed: {response.status_code}",
                details={"response": response.text},
            )

        resources = response.json()
        if not resources:
            raise ValidationError(
                message="No accessible Atlassian cloud resources found. "
                "Ensure the OAuth app has been granted access.",
            )

        # If we have a configured cloud_id, try to match it
        if self._cloud_id:
            for resource in resources:
                if resource.get("id") == self._cloud_id:
                    return resource["id"]

        # Otherwise return the first available resource
        return resources[0]["id"]

    # ------------------------------------------------------------------
    # HTTP helpers
    # ------------------------------------------------------------------

    def _api_base_url(self, cloud_id: str) -> str:
        """Build the Jira REST API base URL for a given cloud ID."""
        return f"{ATLASSIAN_API_BASE}/{cloud_id}/rest/api/3"

    def _api_headers(self, access_token: str) -> dict[str, str]:
        """Build headers for Jira REST API requests."""
        return {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    async def _search_issues(
        self,
        access_token: str,
        cloud_id: str,
        jql: str,
        start_at: int = 0,
        max_results: int = JIRA_MAX_RESULTS,
    ) -> dict[str, Any]:
        """Execute a JQL search against the Jira REST API.

        Args:
            access_token: Atlassian access token.
            cloud_id: Jira cloud ID.
            jql: JQL query string.
            start_at: Pagination offset.
            max_results: Number of results per page (max 100).

        Returns:
            Parsed JSON response from /rest/api/3/search.

        Raises:
            ExternalServiceError: On rate limit (429) or server errors.
        """
        url = f"{self._api_base_url(cloud_id)}/search"
        params = {
            "jql": jql,
            "startAt": start_at,
            "maxResults": max_results,
            "fields": JIRA_DEFAULT_FIELDS,
        }

        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                url,
                headers=self._api_headers(access_token),
                json=params,
            )

        if response.status_code == 429:
            retry_after = response.headers.get("retry-after", "30")
            raise ExternalServiceError(
                message=f"Jira API rate limit exceeded. Retry-After: {retry_after}s",
                details={"retry_after": retry_after, "url": url},
            )

        if response.status_code != 200:
            logger.warning(
                "Jira search API error: status=%s jql=%s body=%s",
                response.status_code,
                jql,
                response.text[:500],
            )
            raise ExternalServiceError(
                message=f"Jira search API error: {response.status_code}",
                details={"status": response.status_code, "body": response.text[:500]},
            )

        return response.json()

    async def _fetch_all_issues_paginated(
        self,
        access_token: str,
        cloud_id: str,
        jql: str,
    ) -> list[dict[str, Any]]:
        """Fetch all issues matching a JQL query with automatic pagination.

        Respects the Jira 10,000 result window limit. If the total exceeds
        this threshold, the caller should use date-range partitioning instead.

        Args:
            access_token: Atlassian access token.
            cloud_id: Jira cloud ID.
            jql: JQL query string.

        Returns:
            List of all issue dicts across all pages.

        Raises:
            ValidationError: If total results exceed the 10,000 window.
        """
        all_issues: list[dict[str, Any]] = []
        start_at = 0

        while True:
            data = await self._search_issues(
                access_token,
                cloud_id,
                jql,
                start_at=start_at,
                max_results=JIRA_MAX_RESULTS,
            )

            issues = data.get("issues", [])
            all_issues.extend(issues)

            is_last = data.get("isLast", False)

            if is_last or not issues:
                break

            start_at += len(issues)

            # Safety check: Jira search API has a hard limit of 10,000
            if start_at >= JIRA_MAX_RESULT_WINDOW and not is_last:
                raise ValidationError(
                    message=f"JQL query returned more than {JIRA_MAX_RESULT_WINDOW} results. "
                    "Use date-range partitioning.",
                    details={"jql": jql},
                )

        return all_issues

    async def _fetch_issues_partitioned(
        self,
        access_token: str,
        cloud_id: str,
        base_jql: str,
        start_date: datetime,
        end_date: datetime,
        partition_days: int = 30,
    ) -> list[dict[str, Any]]:
        """Fetch issues using date-range partitioning for large result sets.

        Splits the date range into chunks of `partition_days` and queries
        each chunk separately to stay within the 10,000 result window.

        Args:
            access_token: Atlassian access token.
            cloud_id: Jira cloud ID.
            base_jql: Base JQL without the date filter.
            start_date: Start of the date range.
            end_date: End of the date range.
            partition_days: Number of days per partition chunk.

        Returns:
            List of all issue dicts across all partitions.
        """
        all_issues: list[dict[str, Any]] = []
        current = start_date

        while current < end_date:
            chunk_end = min(current + timedelta(days=partition_days), end_date)
            date_filter = (
                f" AND updated >= '{current.strftime('%Y-%m-%d %H:%M')}' "
                f"AND updated < '{chunk_end.strftime('%Y-%m-%d %H:%M')}'"
            )
            partition_jql = base_jql + date_filter

            logger.debug(
                "Jira partitioned fetch: %s to %s",
                current.strftime("%Y-%m-%d"),
                chunk_end.strftime("%Y-%m-%d"),
            )

            try:
                issues = await self._fetch_all_issues_paginated(
                    access_token,
                    cloud_id,
                    partition_jql,
                )
                all_issues.extend(issues)
            except ValidationError:
                # Even a single partition exceeds the window — subdivide further
                half_days = max(partition_days // 2, 1)
                if half_days >= partition_days:
                    raise
                sub_issues = await self._fetch_issues_partitioned(
                    access_token,
                    cloud_id,
                    base_jql,
                    current,
                    chunk_end,
                    partition_days=half_days,
                )
                all_issues.extend(sub_issues)

            current = chunk_end

        return all_issues

    # ------------------------------------------------------------------
    # Sync
    # ------------------------------------------------------------------

    async def full_sync(self, access_token: str) -> SyncResult:
        """Fetch all issues from configured Jira projects.

        Iterates through each configured project key, executing JQL searches
        with pagination. For projects exceeding 10,000 issues, automatically
        partitions by date range.

        Args:
            access_token: Atlassian access token.

        Returns:
            SyncResult with counts of items found, processed, and failed.
        """
        result = SyncResult()

        # Resolve cloud ID if not configured
        cloud_id = self._cloud_id or await self.discover_cloud_id(access_token)

        project_keys = self._project_keys
        if not project_keys:
            result.errors = ["No project_keys configured for Jira connector"]
            return result

        documents: list[ConnectorDocument] = []
        try:
            for project_key in project_keys:
                base_jql = f"project = {project_key}"
                if self._jql_filter:
                    base_jql = f"project = {project_key} AND {self._jql_filter}"

                try:
                    # Try a standard paginated fetch first
                    issues = await self._fetch_all_issues_paginated(
                        access_token,
                        cloud_id,
                        base_jql,
                    )
                except ValidationError:
                    # Exceeded 10,000 window — fall back to date partitioning
                    logger.info(
                        "Project %s exceeds result window, using date partitioning",
                        project_key,
                    )
                    # Fetch issues from the last 2 years in 30-day chunks
                    end_date = datetime.now(UTC)
                    start_date = end_date - timedelta(days=730)
                    issues = await self._fetch_issues_partitioned(
                        access_token,
                        cloud_id,
                        base_jql,
                        start_date,
                        end_date,
                    )

                result.items_found += len(issues)

                for issue in issues:
                    try:
                        doc = _issue_to_document(issue, cloud_id, project_key)
                        documents.append(doc)
                        result.items_processed += 1
                    except Exception as e:
                        logger.warning(
                            "Failed to process Jira issue %s: %s",
                            issue.get("key"),
                            e,
                        )
                        result.items_failed += 1

            result.new_watermark = datetime.now(UTC).isoformat()
            result.documents = documents

            logger.info(
                "Jira full sync complete: found=%s processed=%s failed=%s",
                result.items_found,
                result.items_processed,
                result.items_failed,
            )

        except ExternalServiceError:
            raise
        except Exception as e:
            logger.error("Jira full sync failed: %s", e)
            if result.errors is None:
                result.errors = []
            result.errors.append(str(e))

        return result

    async def incremental_sync(
        self,
        access_token: str,
        watermark: str | None = None,
    ) -> SyncResult:
        """Fetch only issues changed since the watermark timestamp.

        Uses JQL with updated>= filter for efficient delta sync.
        Falls back to full sync if no watermark is provided.

        Args:
            access_token: Atlassian access token.
            watermark: ISO 8601 timestamp of last successful sync.

        Returns:
            SyncResult with counts of changed items.
        """
        result = SyncResult()

        if not watermark:
            return await self.full_sync(access_token)

        # Resolve cloud ID
        cloud_id = self._cloud_id or await self.discover_cloud_id(access_token)

        project_keys = self._project_keys
        if not project_keys:
            result.errors = ["No project_keys configured for Jira connector"]
            return result

        # Parse watermark into a datetime for formatting
        try:
            watermark_dt = datetime.fromisoformat(watermark.replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            watermark_dt = datetime.now(UTC) - timedelta(days=7)

        # Format for JQL: Jira accepts 'YYYY-MM-DD HH:mm' format
        watermark_jql = watermark_dt.strftime("%Y-%m-%d %H:%M")

        documents: list[ConnectorDocument] = []
        try:
            for project_key in project_keys:
                delta_jql = f"project = {project_key} AND updated >= '{watermark_jql}'"
                if self._jql_filter:
                    delta_jql = (
                        f"project = {project_key} AND {self._jql_filter} "
                        f"AND updated >= '{watermark_jql}'"
                    )

                try:
                    issues = await self._fetch_all_issues_paginated(
                        access_token,
                        cloud_id,
                        delta_jql,
                    )
                except ValidationError:
                    # Partition by date if needed
                    end_date = datetime.now(UTC)
                    issues = await self._fetch_issues_partitioned(
                        access_token,
                        cloud_id,
                        f"project = {project_key}"
                        + (f" AND {self._jql_filter}" if self._jql_filter else ""),
                        watermark_dt,
                        end_date,
                    )

                result.items_found += len(issues)

                for issue in issues:
                    try:
                        doc = _issue_to_document(issue, cloud_id, project_key)
                        documents.append(doc)
                        result.items_processed += 1
                    except Exception as e:
                        logger.warning(
                            "Failed to process Jira issue %s: %s",
                            issue.get("key"),
                            e,
                        )
                        result.items_failed += 1

            result.new_watermark = datetime.now(UTC).isoformat()
            result.documents = documents

            logger.info(
                "Jira incremental sync complete: found=%s processed=%s failed=%s",
                result.items_found,
                result.items_processed,
                result.items_failed,
            )

        except ExternalServiceError:
            raise
        except Exception as e:
            logger.error("Jira incremental sync failed: %s", e)
            if result.errors is None:
                result.errors = []
            result.errors.append(str(e))

        return result

    # ------------------------------------------------------------------
    # Webhooks
    # ------------------------------------------------------------------

    def verify_webhook_signature(
        self,
        payload: bytes,
        signature: str,
        secret: str,
    ) -> bool:
        """Verify Atlassian Connect JWT signature on incoming Jira webhook.

        Atlassian Connect webhooks include a JWT in the Authorization header.
        For shared-secret based webhooks, we verify using HMAC-SHA256
        with the shared secret.

        Args:
            payload: Raw request body bytes.
            signature: JWT or HMAC signature from the Authorization header.
            secret: Shared secret for HMAC verification.

        Returns:
            True if signature is valid, False otherwise.
        """
        if not secret:
            logger.warning("No webhook secret configured for Jira signature verification")
            return False

        # If the signature looks like a JWT (contains dots), it's an Atlassian Connect JWT.
        # Full JWT verification requires the shared secret and claim validation.
        # For shared-secret based webhooks, we verify using HMAC-SHA256.
        if "." in signature and signature.count(".") == 2:
            import jwt as _jwt

            try:
                _jwt.decode(
                    signature,
                    secret,
                    algorithms=["HS256", "HS512"],
                    options={"verify_signature": True},
                )
                return True
            except _jwt.InvalidTokenError as exc:
                logger.warning("Jira JWT signature verification failed: %s", exc)
                return False

        # HMAC-SHA256 fallback for shared-secret webhooks
        expected_digest = hmac.new(
            secret.encode("utf-8"),
            payload,
            hashlib.sha256,
        ).hexdigest()

        return secrets.compare_digest(expected_digest, signature)

    async def process_webhook(
        self,
        payload: dict[str, Any],
        headers: dict[str, str],
    ) -> SyncResult:
        """Process an incoming Jira webhook event.

        Handles: jira:issue_created, jira:issue_updated.
        Converts the event into a ConnectorDocument for ingestion.

        Args:
            payload: Parsed JSON webhook payload.
            headers: Request headers (for event type detection).

        Returns:
            SyncResult with the processed item count.

        Raises:
            ValidationError: If event type is unsupported or payload is invalid.
        """
        # Event type can be in the webhook body or headers
        event = payload.get("webhookEvent", "")
        if not event:
            # Try to extract from headers
            event = headers.get("x-atlassian-webhook-event", "")

        if not event:
            raise ValidationError(message="Missing webhook event type in payload or headers")

        if event not in SUPPORTED_WEBHOOK_EVENTS:
            logger.debug("Ignoring unsupported Jira webhook event: %s", event)
            return SyncResult()

        result = SyncResult()

        try:
            issue_data = payload.get("issue")
            if not issue_data:
                raise ValidationError(message="Webhook payload missing 'issue' field")

            cloud_id = payload.get("cloudId", self._cloud_id or "unknown")
            project_key = ""

            # Extract project key from issue
            fields = issue_data.get("fields", {})
            project = fields.get("project", {})
            project_key = project.get("key", "")

            if not project_key:
                # Fallback: try to extract from issue key
                issue_key = issue_data.get("key", "")
                if "-" in issue_key:
                    project_key = issue_key.split("-")[0]

            doc = _issue_to_document(issue_data, cloud_id, project_key)
            result.documents = [doc]
            result.items_found = 1
            result.items_processed = 1

            result.new_watermark = datetime.now(UTC).isoformat()

            logger.info(
                "Jira webhook processed: event=%s issue=%s",
                event,
                issue_data.get("key"),
            )

        except ValidationError:
            raise
        except Exception as e:
            logger.error("Jira webhook processing failed for event %s: %s", event, e)
            result.items_failed = 1
            if result.errors is None:
                result.errors = []
            result.errors.append(str(e))

        return result

    # ------------------------------------------------------------------
    # Utility
    # ------------------------------------------------------------------

    @property
    def connector_type(self) -> str:
        """Return the connector type identifier."""
        return "jira"

    @property
    def rate_limit_config(self) -> dict[str, Any]:
        """Return rate limit configuration.

        Jira Cloud uses an hourly quota system. The Retry-After header
        indicates when to retry after hitting the limit.
        """
        return DEFAULT_RATE_LIMIT

    @staticmethod
    def default_config() -> dict[str, Any]:
        """Return default Jira connector configuration."""
        return {
            "client_id": "",
            "client_secret": "",
            "cloud_id": "",
            "project_keys": [],
            "jql_filter": "",
            "scopes": JIRA_OAUTH_SCOPES,
            "max_results": JIRA_MAX_RESULTS,
            "sync_comments": True,
        }
