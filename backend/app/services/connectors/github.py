"""GitHub connector — OAuth, sync, and webhook processing."""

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

GITHUB_AUTH_URL = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_API_BASE = "https://api.github.com"

GITHUB_OAUTH_SCOPES = "repo,read:org"

# GitHub API pagination: max 100 per page
GITHUB_PER_PAGE = 100

# Rate limit config: GitHub App 5K/hr (15K with App), OAuth 5K/hr per user
# We use conservative defaults with backoff
DEFAULT_RATE_LIMIT: dict[str, Any] = {
    "requests_per_second": 1.0,
    "max_retries": 3,
    "backoff_base": 2.0,
}

# Webhook events we handle
SUPPORTED_WEBHOOK_EVENTS: set[str] = {
    "push",
    "pull_request",
    "issues",
    "issue_comment",
}


def _parse_link_header(link_header: str) -> dict[str, str]:
    """Parse GitHub Link header into a dict of rel -> url.

    Example:
        <https://api.github.com/repos/owner/repo/issues?page=2>; rel="next",
        <https://api.github.com/repos/owner/repo/issues?page=34>; rel="last"
    """
    links: dict[str, str] = {}
    for part in link_header.split(","):
        part = part.strip()
        match = re.match(r'<([^>]+)>;\s*rel="([^"]+)"', part)
        if match:
            url, rel = match.groups()
            links[rel] = url
    return links


def _issue_to_document(issue: dict[str, Any], owner: str, repo: str) -> ConnectorDocument:
    """Convert a GitHub issue API response to a ConnectorDocument."""
    title = issue.get("title", "Untitled Issue")
    body = issue.get("body") or ""
    number = issue.get("number", 0)
    state = issue.get("state", "open")
    html_url = issue.get("html_url", "")

    # Build markdown content
    content_parts: list[str] = [f"# {title}", f"**State:** {state}", f"**Number:** #{number}", ""]
    if body:
        content_parts.append(body)

    # Include comments if present (from expanded fetch)
    comments = issue.get("comments_data", [])
    if comments:
        content_parts.append("")
        content_parts.append("---")
        content_parts.append("## Comments")
        for comment in comments:
            author = comment.get("user", {}).get("login", "anonymous")
            comment_body = comment.get("body", "")
            content_parts.append(f"\n### {author}\n\n{comment_body}")

    user = issue.get("user", {})
    author_name = user.get("login") if user else None

    created_at = issue.get("created_at")
    updated_at = issue.get("updated_at")

    return ConnectorDocument(
        external_id=f"github:{owner}/{repo}:issue:{number}",
        title=title,
        content="\n".join(content_parts),
        content_type="markdown",
        external_url=html_url,
        author_name=author_name,
        source_created_at=datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        if created_at
        else None,
        source_updated_at=datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
        if updated_at
        else None,
        metadata={
            "source": "github",
            "type": "issue",
            "owner": owner,
            "repo": repo,
            "number": number,
            "state": state,
        },
    )


def _pr_to_document(pr: dict[str, Any], owner: str, repo: str) -> ConnectorDocument:
    """Convert a GitHub pull request API response to a ConnectorDocument."""
    title = pr.get("title", "Untitled Pull Request")
    body = pr.get("body") or ""
    number = pr.get("number", 0)
    state = pr.get("state", "open")
    merged = pr.get("merged", False)
    html_url = pr.get("html_url", "")

    # Build markdown content
    content_parts: list[str] = [
        f"# {title}",
        f"**State:** {state}",
        f"**Merged:** {'Yes' if merged else 'No'}",
        f"**Number:** #{number}",
        "",
    ]
    if body:
        content_parts.append(body)

    # Add diff summary if available
    diff_url = pr.get("diff_url")
    if diff_url:
        content_parts.append("")
        content_parts.append(f"**Diff:** {diff_url}")

    additions = pr.get("additions")
    deletions = pr.get("deletions")
    if additions is not None and deletions is not None:
        content_parts.append(f"**Changes:** +{additions} -{deletions}")

    user = pr.get("user", {})
    author_name = user.get("login") if user else None

    created_at = pr.get("created_at")
    updated_at = pr.get("updated_at")

    return ConnectorDocument(
        external_id=f"github:{owner}/{repo}:pr:{number}",
        title=title,
        content="\n".join(content_parts),
        content_type="markdown",
        external_url=html_url,
        author_name=author_name,
        source_created_at=datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        if created_at
        else None,
        source_updated_at=datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
        if updated_at
        else None,
        metadata={
            "source": "github",
            "type": "pull_request",
            "owner": owner,
            "repo": repo,
            "number": number,
            "state": state,
            "merged": merged,
        },
    )


class GitHubConnector(BaseConnector):
    """GitHub connector with OAuth, sync, and webhook support.

    Handles:
    - OAuth authorization flow (github.com/login/oauth)
    - Full sync of repos, issues, and pull requests
    - Incremental sync using ?since= timestamp
    - Webhook event processing (push, pull_request, issues, issue_comment)
    - HMAC-SHA256 webhook signature verification
    """

    def __init__(self, connector_id: UUID, organization_id: UUID, config: dict[str, Any]) -> None:
        super().__init__(connector_id, organization_id, config)
        self._client_id: str = config.get("client_id") or settings.GITHUB_CLIENT_ID
        self._client_secret: str = config.get("client_secret") or settings.GITHUB_CLIENT_SECRET
        self._webhook_secret: str = config.get("webhook_secret", "")

    # ------------------------------------------------------------------
    # OAuth
    # ------------------------------------------------------------------

    def get_authorization_url(self, redirect_uri: str, state: str) -> str:
        """Generate the GitHub OAuth authorization URL.

        Args:
            redirect_uri: OAuth callback URL.
            state: CSRF state parameter.

        Returns:
            Full authorization URL.
        """
        params = {
            "client_id": self._client_id,
            "redirect_uri": redirect_uri,
            "scope": GITHUB_OAUTH_SCOPES,
            "state": state,
        }
        return f"{GITHUB_AUTH_URL}?{urlencode(params)}"

    @retry(
        retry=retry_if_exception_type(httpx.HTTPError),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def exchange_code(self, code: str, redirect_uri: str) -> ConnectorAuthResult:
        """Exchange an authorization code for an access token.

        Args:
            code: Authorization code from GitHub OAuth callback.
            redirect_uri: Must match the redirect_uri used in authorization.

        Returns:
            ConnectorAuthResult with access_token and optional refresh_token.

        Raises:
            AuthenticationError: If token exchange fails.
        """
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                GITHUB_TOKEN_URL,
                headers={
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
                json={
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
            )

        if response.status_code != 200:
            raise AuthenticationError(
                message=f"GitHub token exchange failed: {response.status_code}",
                details={"response": response.text},
            )

        data = response.json()
        access_token = data.get("access_token", "")
        if not access_token:
            raise AuthenticationError(
                message="GitHub token exchange returned no access_token",
                details={"response": data},
            )

        # GitHub OAuth tokens don't expire by default, but may have
        # expires_in for GitHub App installations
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
        """Refresh an expired GitHub access token.

        GitHub OAuth tokens don't support refresh tokens in the traditional
        sense. For GitHub Apps, use the refresh_token flow. For classic OAuth,
        re-authorize is required.

        Args:
            refresh_token: Refresh token from initial authorization.

        Returns:
            ConnectorAuthResult with new access_token.

        Raises:
            AuthenticationError: If refresh fails.
        """
        if not refresh_token:
            raise AuthenticationError(
                message="GitHub OAuth does not support token refresh without a refresh_token. "
                "Re-authorize the connection.",
            )

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                GITHUB_TOKEN_URL,
                headers={
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
                json={
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                },
            )

        if response.status_code != 200:
            raise AuthenticationError(
                message=f"GitHub token refresh failed: {response.status_code}",
                details={"response": response.text},
            )

        data = response.json()
        access_token = data.get("access_token", "")
        if not access_token:
            raise AuthenticationError(
                message="GitHub token refresh returned no access_token",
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
    # HTTP helpers
    # ------------------------------------------------------------------

    def _api_headers(self, access_token: str) -> dict[str, str]:
        """Build headers for GitHub API requests."""
        return {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    async def _fetch_paginated(
        self,
        access_token: str,
        url: str,
        params: dict[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch all pages from a GitHub API endpoint.

        Follows Link header pagination automatically.

        Args:
            access_token: GitHub access token.
            url: Full API URL.
            params: Optional query parameters.

        Returns:
            List of all items across all pages.
        """
        all_items: list[dict[str, Any]] = []
        current_url = url
        current_params: dict[str, str] = dict(params) if params else {}

        async with httpx.AsyncClient(timeout=60.0) as client:
            while current_url:
                response = await client.get(
                    current_url,
                    headers=self._api_headers(access_token),
                    params=current_params,
                )

                if response.status_code == 403 and "rate limit" in response.text.lower():
                    raise ExternalServiceError(
                        message="GitHub API rate limit exceeded",
                        details={"url": current_url},
                    )

                if response.status_code != 200:
                    logger.warning(
                        "GitHub API error: %s %s status=%s",
                        current_url,
                        current_params,
                        response.status_code,
                    )
                    break

                items = response.json()
                if isinstance(items, list):
                    all_items.extend(items)

                # Check for next page via Link header
                link_header = response.headers.get("link", "")
                if link_header:
                    links = _parse_link_header(link_header)
                    next_url = links.get("next")
                    if next_url:
                        current_url = next_url
                        current_params = {}  # params are embedded in the next URL
                    else:
                        current_url = ""
                else:
                    current_url = ""

        return all_items

    async def _fetch_repos(self, access_token: str) -> list[dict[str, Any]]:
        """Fetch all repositories accessible to the authenticated user."""
        url = f"{GITHUB_API_BASE}/user/repos"
        params: dict[str, str] = {"type": "all", "per_page": str(GITHUB_PER_PAGE)}
        return await self._fetch_paginated(access_token, url, params)

    async def _fetch_issues(
        self,
        access_token: str,
        owner: str,
        repo: str,
        since: str | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch issues (excluding PRs) for a repository.

        Note: GitHub's /issues endpoint returns both issues and PRs.
        We filter PRs out here and handle them separately.
        """
        url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/issues"
        params: dict[str, str] = {
            "state": "all",
            "per_page": str(GITHUB_PER_PAGE),
            "sort": "updated",
            "direction": "desc",
        }
        if since:
            params["since"] = since

        items = await self._fetch_paginated(access_token, url, params)
        # Filter out pull requests (they have a pull_request key)
        return [item for item in items if "pull_request" not in item]

    async def _fetch_pulls(
        self,
        access_token: str,
        owner: str,
        repo: str,
        since: str | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch pull requests for a repository."""
        url = f"{GITHUB_API_BASE}/repos/{owner}/{repo}/pulls"
        params: dict[str, str] = {
            "state": "all",
            "per_page": str(GITHUB_PER_PAGE),
            "sort": "updated",
            "direction": "desc",
        }
        if since:
            params["since"] = since

        return await self._fetch_paginated(access_token, url, params)

    # ------------------------------------------------------------------
    # Sync
    # ------------------------------------------------------------------

    async def full_sync(self, access_token: str) -> SyncResult:
        """Fetch all repos, issues, and PRs from GitHub.

        Iterates through all accessible repositories, then fetches all
        issues and pull requests for each.

        Args:
            access_token: GitHub access token.

        Returns:
            SyncResult with counts of items found, processed, and failed.
        """
        result = SyncResult()
        documents: list[ConnectorDocument] = []

        try:
            repos = await self._fetch_repos(access_token)
            result.items_found += len(repos)

            for repo_data in repos:
                owner = repo_data.get("owner", {}).get("login", "")
                repo_name = repo_data.get("name", "")
                full_name = repo_data.get("full_name", "")

                if not owner or not repo_name:
                    result.items_failed += 1
                    continue

                try:
                    # Fetch issues (excluding PRs)
                    issues = await self._fetch_issues(access_token, owner, repo_name)
                    for issue in issues:
                        try:
                            doc = _issue_to_document(issue, owner, repo_name)
                            documents.append(doc)
                            result.items_processed += 1
                        except Exception as e:
                            logger.warning(
                                "Failed to process issue %s/%s#%s: %s",
                                owner,
                                repo_name,
                                issue.get("number"),
                                e,
                            )
                            result.items_failed += 1

                    # Fetch pull requests
                    pulls = await self._fetch_pulls(access_token, owner, repo_name)
                    for pr in pulls:
                        try:
                            doc = _pr_to_document(pr, owner, repo_name)
                            documents.append(doc)
                            result.items_processed += 1
                        except Exception as e:
                            logger.warning(
                                "Failed to process PR %s/%s#%s: %s",
                                owner,
                                repo_name,
                                pr.get("number"),
                                e,
                            )
                            result.items_failed += 1

                except ExternalServiceError:
                    # Rate limited — stop and return partial results
                    logger.warning(
                        "Rate limited during sync of %s, returning partial results",
                        full_name,
                    )
                    break
                except Exception as e:
                    logger.warning("Failed to sync repo %s: %s", full_name, e)
                    result.items_failed += 1

            result.new_watermark = datetime.now(UTC).isoformat()
            result.documents = documents

            logger.info(
                "GitHub full sync complete: found=%s processed=%s failed=%s",
                result.items_found,
                result.items_processed,
                result.items_failed,
            )

        except ExternalServiceError:
            raise
        except Exception as e:
            logger.error("GitHub full sync failed: %s", e)
            if result.errors is None:
                result.errors = []
            result.errors.append(str(e))

        return result

    async def incremental_sync(
        self,
        access_token: str,
        watermark: str | None = None,
    ) -> SyncResult:
        """Fetch only items changed since the watermark timestamp.

        Uses GitHub's ?since= parameter for efficient delta sync.

        Args:
            access_token: GitHub access token.
            watermark: ISO 8601 timestamp of last successful sync.

        Returns:
            SyncResult with counts of changed items.
        """
        result = SyncResult()
        documents: list[ConnectorDocument] = []

        if not watermark:
            # No watermark — fall back to full sync
            return await self.full_sync(access_token)

        # Ensure watermark is in ISO 8601 format for GitHub API
        since_param = watermark.replace("+00:00", "Z") if "+00:00" in watermark else watermark

        try:
            repos = await self._fetch_repos(access_token)
            result.items_found += len(repos)

            for repo_data in repos:
                owner = repo_data.get("owner", {}).get("login", "")
                repo_name = repo_data.get("name", "")
                full_name = repo_data.get("full_name", "")

                if not owner or not repo_name:
                    result.items_failed += 1
                    continue

                try:
                    # Fetch updated issues
                    issues = await self._fetch_issues(
                        access_token,
                        owner,
                        repo_name,
                        since=since_param,
                    )
                    for issue in issues:
                        try:
                            doc = _issue_to_document(issue, owner, repo_name)
                            documents.append(doc)
                            result.items_processed += 1
                        except Exception as e:
                            logger.warning(
                                "Failed to process issue %s/%s#%s: %s",
                                owner,
                                repo_name,
                                issue.get("number"),
                                e,
                            )
                            result.items_failed += 1

                    # Fetch updated pull requests
                    pulls = await self._fetch_pulls(
                        access_token,
                        owner,
                        repo_name,
                        since=since_param,
                    )
                    for pr in pulls:
                        try:
                            doc = _pr_to_document(pr, owner, repo_name)
                            documents.append(doc)
                            result.items_processed += 1
                        except Exception as e:
                            logger.warning(
                                "Failed to process PR %s/%s#%s: %s",
                                owner,
                                repo_name,
                                pr.get("number"),
                                e,
                            )
                            result.items_failed += 1

                except ExternalServiceError:
                    logger.warning(
                        "Rate limited during incremental sync of %s",
                        full_name,
                    )
                    break
                except Exception as e:
                    logger.warning("Failed to incremental sync repo %s: %s", full_name, e)
                    result.items_failed += 1

            result.new_watermark = datetime.now(UTC).isoformat()
            result.documents = documents

            logger.info(
                "GitHub incremental sync complete: found=%s processed=%s failed=%s",
                result.items_found,
                result.items_processed,
                result.items_failed,
            )

        except ExternalServiceError:
            raise
        except Exception as e:
            logger.error("GitHub incremental sync failed: %s", e)
            if result.errors is None:
                result.errors = []
            result.errors.append(str(e))

        return result

    # ------------------------------------------------------------------
    # Webhooks
    # ------------------------------------------------------------------

    def verify_webhook_signature(self, payload: bytes, signature: str, secret: str) -> bool:
        """Verify HMAC-SHA256 signature on incoming GitHub webhook.

        GitHub sends the signature in the X-Hub-Signature-256 header
        as: sha256=<hex-digest>

        Args:
            payload: Raw request body bytes.
            signature: Value from X-Hub-Signature-256 header.
            secret: Webhook secret for HMAC computation.

        Returns:
            True if signature is valid, False otherwise.
        """
        if not secret:
            logger.warning("No webhook secret configured for signature verification")
            return False

        expected_digest = hmac.new(
            secret.encode("utf-8"),
            payload,
            hashlib.sha256,
        ).hexdigest()
        expected_signature = f"sha256={expected_digest}"

        return secrets.compare_digest(expected_signature, signature)

    async def process_webhook(
        self,
        payload: dict[str, Any],
        headers: dict[str, str],
    ) -> SyncResult:
        """Process an incoming GitHub webhook event.

        Handles: push, pull_request, issues, issue_comment.
        Converts the event into a ConnectorDocument for ingestion.

        Args:
            payload: Parsed JSON webhook payload.
            headers: Request headers (for event type detection).

        Returns:
            SyncResult with the processed item count.

        Raises:
            ValidationError: If event type is unsupported or payload is invalid.
        """
        event = headers.get("x-github-event", "")
        if not event:
            raise ValidationError(message="Missing X-GitHub-Event header")

        if event not in SUPPORTED_WEBHOOK_EVENTS:
            logger.debug("Ignoring unsupported GitHub webhook event: %s", event)
            return SyncResult()

        result = SyncResult()
        webhook_docs: list[ConnectorDocument] = []

        try:
            if event == "push":
                doc = self._process_push_event(payload)
                if doc:
                    webhook_docs.append(doc)
                    result.items_processed = 1
                    result.items_found = 1

            elif event == "pull_request":
                doc = self._process_pull_request_event(payload)
                if doc:
                    webhook_docs.append(doc)
                    result.items_processed = 1
                    result.items_found = 1

            elif event == "issues":
                doc = self._process_issues_event(payload)
                if doc:
                    webhook_docs.append(doc)
                    result.items_processed = 1
                    result.items_found = 1

            elif event == "issue_comment":
                doc = self._process_issue_comment_event(payload)
                if doc:
                    webhook_docs.append(doc)
                    result.items_processed = 1
                    result.items_found = 1

            result.new_watermark = datetime.now(UTC).isoformat()
            result.documents = webhook_docs

            logger.info(
                "GitHub webhook processed: event=%s processed=%s",
                event,
                result.items_processed,
            )

        except Exception as e:
            logger.error("GitHub webhook processing failed for event %s: %s", event, e)
            result.items_failed = 1
            if result.errors is None:
                result.errors = []
            result.errors.append(str(e))

        return result

    def _process_push_event(self, payload: dict[str, Any]) -> ConnectorDocument | None:
        """Process a push webhook event into a document."""
        repo_full_name = payload.get("repository", {}).get("full_name", "unknown")
        ref = payload.get("ref", "unknown")
        head_commit = payload.get("head_commit", {})
        commits = payload.get("commits", [])

        commit_messages: list[str] = []
        for commit in commits[:10]:  # Limit to first 10 commits
            msg = commit.get("message", "")
            author = commit.get("author", {}).get("name", "unknown")
            commit_messages.append(f"- {author}: {msg}")

        content_parts: list[str] = [
            f"# Push to {repo_full_name}",
            f"**Ref:** {ref}",
            f"**Commits:** {len(commits)}",
            "",
            "## Commits",
        ]
        content_parts.extend(commit_messages)

        pusher = payload.get("pusher", {})
        created_at = payload.get("created_at") or payload.get("head_commit", {}).get("timestamp")

        return ConnectorDocument(
            external_id=f"github:{repo_full_name}:push:{head_commit.get('id', 'unknown')}",
            title=f"Push to {ref} in {repo_full_name}",
            content="\n".join(content_parts),
            content_type="markdown",
            author_name=pusher.get("name"),
            source_created_at=datetime.fromisoformat(created_at.replace("Z", "+00:00"))
            if created_at
            else None,
            metadata={
                "source": "github",
                "type": "push",
                "repo": repo_full_name,
                "ref": ref,
                "commit_count": len(commits),
            },
        )

    def _process_pull_request_event(self, payload: dict[str, Any]) -> ConnectorDocument | None:
        """Process a pull_request webhook event into a document."""
        pr = payload.get("pull_request", {})
        if not pr:
            return None

        repo = payload.get("repository", {})
        owner = repo.get("owner", {}).get("login", "")
        repo_name = repo.get("name", "")

        return _pr_to_document(pr, owner, repo_name)

    def _process_issues_event(self, payload: dict[str, Any]) -> ConnectorDocument | None:
        """Process an issues webhook event into a document."""
        issue = payload.get("issue", {})
        if not issue:
            return None

        repo = payload.get("repository", {})
        owner = repo.get("owner", {}).get("login", "")
        repo_name = repo.get("name", "")

        return _issue_to_document(issue, owner, repo_name)

    def _process_issue_comment_event(self, payload: dict[str, Any]) -> ConnectorDocument | None:
        """Process an issue_comment webhook event into a document."""
        issue = payload.get("issue", {})
        comment = payload.get("comment", {})
        if not issue or not comment:
            return None

        repo = payload.get("repository", {})
        owner = repo.get("owner", {}).get("login", "")
        repo_name = repo.get("name", "")
        number = issue.get("number", 0)

        comment_author = comment.get("user", {}).get("login", "anonymous")
        comment_body = comment.get("body", "")
        comment_id = comment.get("id", 0)

        content_parts: list[str] = [
            f"# Comment on {issue.get('title', 'Issue')} #{number}",
            f"**Author:** {comment_author}",
            "",
            comment_body,
        ]

        created_at = comment.get("created_at")

        return ConnectorDocument(
            external_id=f"github:{owner}/{repo_name}:issue_comment:{comment_id}",
            title=f"Comment on #{number} by {comment_author}",
            content="\n".join(content_parts),
            content_type="markdown",
            author_name=comment_author,
            source_created_at=datetime.fromisoformat(created_at.replace("Z", "+00:00"))
            if created_at
            else None,
            metadata={
                "source": "github",
                "type": "issue_comment",
                "owner": owner,
                "repo": repo_name,
                "issue_number": number,
                "comment_id": comment_id,
            },
        )

    # ------------------------------------------------------------------
    # Utility
    # ------------------------------------------------------------------

    @property
    def connector_type(self) -> str:
        """Return the connector type identifier."""
        return "github"

    @property
    def rate_limit_config(self) -> dict[str, Any]:
        """Return rate limit configuration."""
        return DEFAULT_RATE_LIMIT

    @staticmethod
    def default_config() -> dict[str, Any]:
        """Return default GitHub connector configuration."""
        return {
            "client_id": "",
            "client_secret": "",
            "webhook_secret": "",
            "scopes": GITHUB_OAUTH_SCOPES,
            "per_page": GITHUB_PER_PAGE,
            "sync_issues": True,
            "sync_pull_requests": True,
            "sync_pushes": True,
        }
