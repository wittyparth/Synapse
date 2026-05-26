"""Google Drive connector — OAuth, sync, delta changes, and Pub/Sub webhook processing.

Handles OAuth 2.0 authorization, full/incremental sync via the Drive v3 API,
delta sync using the Changes API with page tokens, shared drive support,
and Google Cloud Pub/Sub webhook verification via JWT.
"""

from __future__ import annotations

import base64
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.core.config import settings
from app.core.exceptions import AuthenticationError, ExternalServiceError
from app.services.connectors.base import (
    BaseConnector,
    ConnectorAuthResult,
    ConnectorDocument,
    SyncResult,
)

logger = logging.getLogger(__name__)

# --- Constants ---

GOOGLE_OAUTH_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_DRIVE_API_BASE = "https://www.googleapis.com/drive/v3"
GOOGLE_CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"

GOOGLE_DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.readonly"

# Google Drive API rate limit: 12,000 requests per minute per user (200/s),
# but per-project default is 1,000 requests per 100 seconds (10/s).
GOOGLE_DRIVE_RATE_LIMIT_RPS = 10

# Pagination
GOOGLE_DRIVE_PAGE_SIZE = 1000

# Fields to request when listing files
FILE_LIST_FIELDS = (
    "nextPageToken,files(id,name,mimeType,modifiedTime,createdTime,"
    "owners,lastModifyingUser,webViewLink,driveId,parents,size,trashed)"
)

# Fields for change list responses
CHANGE_LIST_FIELDS = "nextPageToken,newStartPageToken,changes(type,removed,fileId,driveId,file)"

# Google Docs MIME types that support text export
GOOGLE_DOCS_MIME = "application/vnd.google-apps.document"
GOOGLE_SHEETS_MIME = "application/vnd.google-apps.spreadsheet"
GOOGLE_SLIDES_MIME = "application/vnd.google-apps.presentation"
GOOGLE_APPS_SCRIPT_MIME = "application/vnd.google-apps.script"
GOOGLE_FOLDER_MIME = "application/vnd.google-apps.folder"

# Export MIME type mapping for Google-native formats
GOOGLE_EXPORT_MIME_MAP: dict[str, str] = {
    GOOGLE_DOCS_MIME: "text/plain",
    GOOGLE_SHEETS_MIME: "text/csv",
    GOOGLE_SLIDES_MIME: "text/plain",
}

# MIME types we can ingest as text content
TEXT_CONTENT_TYPES: set[str] = {
    "text/plain",
    "text/html",
    "text/csv",
    "text/markdown",
    "application/json",
    "application/xml",
    "application/javascript",
    "text/xml",
}

# Maximum file size to download for content extraction (10 MB)
MAX_DOWNLOAD_SIZE_BYTES = 10 * 1024 * 1024


class GoogleDriveAPIError(Exception):
    """Raised when the Google Drive API returns an error."""

    def __init__(self, status_code: int, message: str, code: str | None = None) -> None:
        self.status_code = status_code
        self.message = message
        self.code = code
        super().__init__(f"Google Drive API error {status_code}: {message}")


def _drive_headers(access_token: str) -> dict[str, str]:
    """Build standard Google Drive API request headers."""
    return {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
    }


def _parse_google_timestamp(ts: str | None) -> datetime | None:
    """Parse an RFC 3339 timestamp from Google Drive into a timezone-aware datetime."""
    if ts is None:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


def _extract_author(file_data: dict[str, Any]) -> tuple[str | None, str | None]:
    """Extract author name and email from a Google Drive file object.

    Prefers lastModifyingUser, falls back to the first owner.
    """
    modifier = file_data.get("lastModifyingUser") or {}
    name = modifier.get("displayName")
    email = modifier.get("emailAddress")

    if not name:
        owners = file_data.get("owners", [])
        if owners:
            owner = owners[0]
            name = owner.get("displayName")
            email = email or owner.get("emailAddress")

    return name, email


def _is_google_native(mime_type: str) -> bool:
    """Return True if the MIME type is a Google-native format (Docs, Sheets, Slides)."""
    return mime_type.startswith("application/vnd.google-apps.")


def _is_exportable(mime_type: str) -> bool:
    """Return True if the file can be exported to a text format."""
    return mime_type in GOOGLE_EXPORT_MIME_MAP


def _is_downloadable_text(mime_type: str) -> bool:
    """Return True if the file is a non-Google text format we can ingest."""
    return mime_type in TEXT_CONTENT_TYPES


def _file_to_document(file_data: dict[str, Any], content: str = "") -> ConnectorDocument:
    """Convert a Google Drive file API response into a ConnectorDocument."""
    file_id = file_data["id"]
    name = file_data.get("name", "Untitled")
    mime_type = file_data.get("mimeType", "")
    web_view_link = file_data.get("webViewLink")
    drive_id = file_data.get("driveId")

    author_name, author_email = _extract_author(file_data)

    source_created_at = _parse_google_timestamp(file_data.get("createdTime"))
    source_updated_at = _parse_google_timestamp(file_data.get("modifiedTime"))

    # Determine content type for the normalized document
    if mime_type == GOOGLE_DOCS_MIME:
        content_type = "text"
    elif mime_type == GOOGLE_SHEETS_MIME:
        content_type = "structured"
    elif mime_type == GOOGLE_SLIDES_MIME:
        content_type = "text"
    elif mime_type in ("text/html", "text/markdown"):
        content_type = "markdown" if mime_type == "text/markdown" else "html"
    elif mime_type == "application/json":
        content_type = "structured"
    else:
        content_type = "text"

    metadata: dict[str, Any] = {
        "mime_type": mime_type,
        "drive_id": drive_id,
        "parents": file_data.get("parents", []),
        "size": file_data.get("size"),
        "trashed": file_data.get("trashed", False),
    }

    return ConnectorDocument(
        external_id=file_id,
        title=name,
        content=content,
        content_type=content_type,
        external_url=web_view_link,
        author_name=author_name,
        author_email=author_email,
        source_created_at=source_created_at,
        source_updated_at=source_updated_at,
        metadata=metadata,
    )


_cached_certs: dict[str, str] = {}
_cached_certs_timestamp: datetime | None = None


def _fetch_google_public_keys() -> dict[str, str]:
    """Fetch Google's current public keys from JWKS, cached for 1 hour."""
    global _cached_certs, _cached_certs_timestamp
    now = datetime.now(UTC)
    if (
        _cached_certs
        and _cached_certs_timestamp is not None
        and (now - _cached_certs_timestamp).total_seconds() < 3600
    ):
        return _cached_certs

    try:
        import httpx

        response = httpx.get(GOOGLE_CERTS_URL, timeout=10)
        response.raise_for_status()
        certs_data = response.json()

        keys: dict[str, str] = {}
        for key_info in certs_data.get("keys", []):
            kid = key_info.get("kid")
            if kid:
                import jwt as pyjwt

                public_key = pyjwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(key_info))
                keys[kid] = public_key  # type: ignore[assignment]

        _cached_certs = keys
        _cached_certs_timestamp = now
        return keys

    except (httpx.HTTPError, json.JSONDecodeError, Exception) as exc:
        logger.warning("Failed to fetch Google public keys: %s", exc)
        return _cached_certs if _cached_certs else {}


class GoogleDriveConnector(BaseConnector):
    """Google Drive connector with OAuth, sync, delta changes, and Pub/Sub webhooks.

    Handles:
    - OAuth 2.0 authorization flow (accounts.google.com)
    - Full sync of all accessible files (My Drive + shared drives)
    - Incremental sync using the Changes API with page tokens
    - Shared drive tracking with separate change logs
    - Google Cloud Pub/Sub webhook verification via JWT
    - Content extraction: Google Docs export, binary file download
    """

    def __init__(self, connector_id: UUID, organization_id: UUID, config: dict[str, Any]) -> None:
        super().__init__(connector_id, organization_id, config)
        self._client_id: str = config.get("client_id") or settings.GOOGLE_CLIENT_ID
        self._client_secret: str = config.get("client_secret") or settings.GOOGLE_CLIENT_SECRET

    # ------------------------------------------------------------------
    # OAuth
    # ------------------------------------------------------------------

    def get_authorization_url(self, redirect_uri: str, state: str) -> str:
        """Generate the Google OAuth 2.0 authorization URL.

        Requests offline access to obtain a refresh token for long-lived sync.
        """
        params = httpx.QueryParams(
            {
                "client_id": self._client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": GOOGLE_DRIVE_SCOPE,
                "access_type": "offline",
                "prompt": "consent",
                "state": state,
                "include_granted_scopes": "true",
            }
        )
        return f"{GOOGLE_OAUTH_AUTH_URL}?{params}"

    @retry(
        retry=retry_if_exception_type((httpx.HTTPError, GoogleDriveAPIError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def exchange_code(self, code: str, redirect_uri: str) -> ConnectorAuthResult:
        """Exchange an authorization code for access and refresh tokens.

        Google returns both tokens on the initial authorization. The refresh
        token is only provided on the first authorization (or when
        prompt=consent is used).
        """
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                GOOGLE_OAUTH_TOKEN_URL,
                data={
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "code": code,
                    "grant_type": "authorization_code",
                    "redirect_uri": redirect_uri,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )

            if response.status_code != 200:
                raise AuthenticationError(
                    message=f"Google token exchange failed: {response.status_code}",
                    details={"response": response.text},
                )

            data = response.json()

        access_token = data["access_token"]
        refresh_token = data.get("refresh_token")
        expires_in = data.get("expires_in")
        expires_at: datetime | None = None
        if expires_in:
            expires_at = datetime.now(UTC) + timedelta(seconds=int(expires_in))

        return ConnectorAuthResult(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_at=expires_at,
            raw_response=data,
        )

    @retry(
        retry=retry_if_exception_type((httpx.HTTPError, GoogleDriveAPIError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def refresh_access_token(self, refresh_token: str) -> ConnectorAuthResult:
        """Refresh an expired access token using the refresh token.

        Google refresh tokens do not expire unless revoked. The response
        includes a new access token but the same refresh token.
        """
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                GOOGLE_OAUTH_TOKEN_URL,
                data={
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )

            if response.status_code != 200:
                raise AuthenticationError(
                    message=f"Google token refresh failed: {response.status_code}",
                    details={"response": response.text},
                )

            data = response.json()

        access_token = data["access_token"]
        expires_in = data.get("expires_in")
        expires_at: datetime | None = None
        if expires_in:
            expires_at = datetime.now(UTC) + timedelta(seconds=int(expires_in))

        return ConnectorAuthResult(
            access_token=access_token,
            refresh_token=refresh_token,  # Google doesn't rotate refresh tokens
            expires_at=expires_at,
            raw_response=data,
        )

    # ------------------------------------------------------------------
    # HTTP helpers
    # ------------------------------------------------------------------

    @retry(
        retry=retry_if_exception_type((httpx.HTTPError, GoogleDriveAPIError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    async def _api_get(
        self,
        access_token: str,
        path: str,
        params: dict[str, str | int | bool] | None = None,
    ) -> dict[str, Any]:
        """Make an authenticated GET request to the Google Drive API.

        Raises GoogleDriveAPIError on 4xx/5xx responses (except 429 which
        triggers a retry via tenacity).
        """
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.get(
                f"{GOOGLE_DRIVE_API_BASE}{path}",
                headers=_drive_headers(access_token),
                params=params,
            )

            if response.status_code == 403:
                error_data = (
                    response.json()
                    if response.headers.get("content-type", "").startswith("application/json")
                    else {}
                )
                error_msg = error_data.get("error", {}).get("message", "Forbidden")
                if "rate limit" in error_msg.lower() or "quota" in error_msg.lower():
                    raise GoogleDriveAPIError(
                        status_code=403,
                        message="Rate limit exceeded",
                        code="rateLimitExceeded",
                    )
                raise GoogleDriveAPIError(status_code=403, message=error_msg)

            if response.status_code == 429:
                raise GoogleDriveAPIError(
                    status_code=429,
                    message="Too many requests",
                    code="rateLimitExceeded",
                )

            if response.status_code >= 400:
                error_data = (
                    response.json()
                    if response.headers.get("content-type", "").startswith("application/json")
                    else {}
                )
                error_msg = error_data.get("error", {}).get("message", response.text)
                raise GoogleDriveAPIError(
                    status_code=response.status_code,
                    message=str(error_msg),
                )

            return response.json()

    async def _download_content(self, access_token: str, file_id: str, mime_type: str) -> str:
        """Download file content, using export for Google-native formats.

        Google Docs/Sheets/Slides are exported to text formats.
        Other files are downloaded via alt=media if they are text-based
        and under the size limit.

        Returns the text content, or an empty string if the file cannot
        be extracted as text.
        """
        async with httpx.AsyncClient(timeout=120.0) as client:
            if _is_exportable(mime_type):
                export_mime = GOOGLE_EXPORT_MIME_MAP[mime_type]
                response = await client.get(
                    f"{GOOGLE_DRIVE_API_BASE}/files/{file_id}/export",
                    headers=_drive_headers(access_token),
                    params={"mimeType": export_mime},
                )
            elif _is_downloadable_text(mime_type):
                response = await client.get(
                    f"{GOOGLE_DRIVE_API_BASE}/files/{file_id}",
                    headers=_drive_headers(access_token),
                    params={"alt": "media"},
                )
            else:
                # Binary or unsupported format — no text content
                return ""

            if response.status_code != 200:
                logger.warning(
                    "Failed to download content for file %s: status=%s",
                    file_id,
                    response.status_code,
                )
                return ""

            # Guard against very large responses
            content_length = response.headers.get("content-length")
            if content_length and int(content_length) > MAX_DOWNLOAD_SIZE_BYTES:
                logger.warning(
                    "File %s exceeds max download size (%s bytes), skipping content",
                    file_id,
                    content_length,
                )
                return ""

            return response.text

    # ------------------------------------------------------------------
    # Shared drive helpers
    # ------------------------------------------------------------------

    async def _list_shared_drives(self, access_token: str) -> list[dict[str, Any]]:
        """List all shared drives accessible to the authenticated user.

        Returns a list of drive objects with id and name fields.
        """
        all_drives: list[dict[str, Any]] = []
        page_token: str | None = None

        while True:
            params: dict[str, str | int | bool] = {"pageSize": 100}
            if page_token:
                params["pageToken"] = page_token

            data = await self._api_get(access_token, "/drives", params=params)
            all_drives.extend(data.get("drives", []))

            page_token = data.get("nextPageToken")
            if not page_token:
                break

        return all_drives

    async def _get_start_page_token(
        self,
        access_token: str,
        drive_id: str | None = None,
    ) -> str:
        """Get the starting page token for the Changes API.

        Shared drives require a separate start page token obtained with
        the driveId parameter.
        """
        params: dict[str, str | int | bool] = {"supportsAllDrives": True}
        if drive_id:
            params["driveId"] = drive_id

        data = await self._api_get(access_token, "/changes/startPageToken", params=params)
        token = data.get("startPageToken", "")
        if not token:
            raise GoogleDriveAPIError(
                status_code=500,
                message="Google Drive returned empty startPageToken",
            )
        return token

    # ------------------------------------------------------------------
    # File listing
    # ------------------------------------------------------------------

    async def _list_files(
        self,
        access_token: str,
        *,
        drive_id: str | None = None,
        page_token: str | None = None,
        query: str | None = None,
    ) -> dict[str, Any]:
        """List files from Google Drive with pagination.

        Excludes folders by default. Shared drives require supportsAllDrives
        and includeItemsFromAllDrives parameters.
        """
        default_query = "mimeType!='application/vnd.google-apps.folder' and trashed=false"
        full_query = f"({default_query}) and ({query})" if query else default_query

        params: dict[str, str | int | bool] = {
            "q": full_query,
            "pageSize": GOOGLE_DRIVE_PAGE_SIZE,
            "fields": FILE_LIST_FIELDS,
            "supportsAllDrives": True,
            "includeItemsFromAllDrives": True,
        }
        if drive_id:
            params["driveId"] = drive_id
            params["corpora"] = "drive"
        if page_token:
            params["pageToken"] = page_token

        return await self._api_get(access_token, "/files", params=params)

    async def _list_all_files(
        self,
        access_token: str,
        *,
        drive_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Iterate through all pages of file listings."""
        all_files: list[dict[str, Any]] = []
        page_token: str | None = None

        while True:
            data = await self._list_files(
                access_token,
                drive_id=drive_id,
                page_token=page_token,
            )
            all_files.extend(data.get("files", []))

            page_token = data.get("nextPageToken")
            if not page_token:
                break

        return all_files

    # ------------------------------------------------------------------
    # Changes API (delta sync)
    # ------------------------------------------------------------------

    async def _fetch_changes(
        self,
        access_token: str,
        page_token: str,
        *,
        drive_id: str | None = None,
    ) -> dict[str, Any]:
        """Fetch a page of changes since the given page token.

        Shared drives require the driveId parameter and return a separate
        change stream from My Drive.
        """
        params: dict[str, str | int | bool] = {
            "pageToken": page_token,
            "pageSize": GOOGLE_DRIVE_PAGE_SIZE,
            "fields": CHANGE_LIST_FIELDS,
            "supportsAllDrives": True,
            "includeItemsFromAllDrives": True,
            "includeRemoved": True,
        }
        if drive_id:
            params["driveId"] = drive_id

        return await self._api_get(access_token, "/changes", params=params)

    # ------------------------------------------------------------------
    # Sync
    # ------------------------------------------------------------------

    async def full_sync(self, access_token: str) -> SyncResult:
        """Fetch all files from My Drive and all accessible shared drives.

        Iterates through all files, downloads content for text-exportable
        files, and converts each to a ConnectorDocument.

        The watermark returned is the start page token for future
        incremental syncs via the Changes API.
        """
        result = SyncResult()
        documents: list[ConnectorDocument] = []

        try:
            # 1. Sync My Drive files
            my_drive_files = await self._list_all_files(access_token)
            result.items_found += len(my_drive_files)

            for file_data in my_drive_files:
                try:
                    doc = await self._process_file(access_token, file_data)
                    documents.append(doc)
                    result.items_processed += 1
                except Exception as exc:
                    logger.warning(
                        "Failed to process Drive file %s: %s",
                        file_data.get("id"),
                        exc,
                    )
                    result.items_failed += 1
                    if result.errors is None:
                        result.errors = []
                    result.errors.append(f"File {file_data.get('id')}: {exc}")

            # 2. Sync shared drives
            shared_drives = await self._list_shared_drives(access_token)
            for drive in shared_drives:
                drive_id = drive.get("id", "")
                drive_name = drive.get("name", "Unknown Drive")
                if not drive_id:
                    continue

                try:
                    drive_files = await self._list_all_files(
                        access_token,
                        drive_id=drive_id,
                    )
                    result.items_found += len(drive_files)

                    for file_data in drive_files:
                        try:
                            doc = await self._process_file(access_token, file_data)
                            documents.append(doc)
                            result.items_processed += 1
                        except Exception as exc:
                            logger.warning(
                                "Failed to process file %s in shared drive %s: %s",
                                file_data.get("id"),
                                drive_name,
                                exc,
                            )
                            result.items_failed += 1
                            if result.errors is None:
                                result.errors = []
                            result.errors.append(
                                f"Shared drive '{drive_name}' file {file_data.get('id')}: {exc}"
                            )
                except Exception as exc:
                    logger.warning(
                        "Failed to sync shared drive %s (%s): %s",
                        drive_name,
                        drive_id,
                        exc,
                    )
                    result.items_failed += 1
                    if result.errors is None:
                        result.errors = []
                    result.errors.append(f"Shared drive '{drive_name}': {exc}")

            # 3. Get start page tokens for future incremental syncs
            # My Drive token
            my_drive_token = await self._get_start_page_token(access_token)
            # Shared drive tokens
            shared_tokens: dict[str, str] = {}
            for drive in shared_drives:
                drive_id = drive.get("id", "")
                if drive_id:
                    try:
                        token = await self._get_start_page_token(
                            access_token,
                            drive_id=drive_id,
                        )
                        shared_tokens[drive_id] = token
                    except Exception as exc:
                        logger.warning(
                            "Failed to get start page token for shared drive %s: %s",
                            drive_id,
                            exc,
                        )

            # Store page tokens as the watermark (JSON-encoded)
            watermark_data: dict[str, Any] = {
                "my_drive_token": my_drive_token,
                "shared_drive_tokens": shared_tokens,
                "synced_at": datetime.now(UTC).isoformat(),
            }
            result.new_watermark = json.dumps(watermark_data)

        except ExternalServiceError:
            raise
        except Exception as exc:
            logger.error("Google Drive full sync failed: %s", exc)
            if result.errors is None:
                result.errors = []
            result.errors.append(str(exc))

        # Attach documents for downstream processing
        result.documents = documents

        logger.info(
            "Google Drive full sync complete: found=%s processed=%s failed=%s",
            result.items_found,
            result.items_processed,
            result.items_failed,
        )

        return result

    async def incremental_sync(self, access_token: str, watermark: str | None) -> SyncResult:
        """Fetch only files changed since the last sync using the Changes API.

        The watermark is a JSON-encoded dict containing page tokens for
        My Drive and each tracked shared drive. If no watermark is provided,
        falls back to a full sync.

        Shared drives are tracked separately because each has its own
        change stream with independent page tokens.
        """
        if not watermark:
            return await self.full_sync(access_token)

        result = SyncResult()
        documents: list[ConnectorDocument] = []

        try:
            watermark_data: dict[str, Any] = json.loads(watermark)
        except (json.JSONDecodeError, TypeError):
            logger.warning("Invalid watermark format, falling back to full sync")
            return await self.full_sync(access_token)

        my_drive_token = watermark_data.get("my_drive_token")
        shared_drive_tokens: dict[str, str] = watermark_data.get("shared_drive_tokens", {})

        try:
            # 1. Process My Drive changes
            if my_drive_token:
                await self._process_changes(
                    access_token,
                    my_drive_token,
                    result,
                    documents,
                    drive_id=None,
                    drive_label="My Drive",
                )

            # 2. Process shared drive changes
            for drive_id, token in shared_drive_tokens.items():
                await self._process_changes(
                    access_token,
                    token,
                    result,
                    documents,
                    drive_id=drive_id,
                    drive_label=f"Shared Drive {drive_id}",
                )

            # 3. Discover any new shared drives and initialize their tokens
            current_shared_drives = await self._list_shared_drives(access_token)
            new_shared_tokens: dict[str, str] = dict(shared_drive_tokens)
            for drive in current_shared_drives:
                drive_id = drive.get("id", "")
                if drive_id and drive_id not in shared_drive_tokens:
                    try:
                        token = await self._get_start_page_token(
                            access_token,
                            drive_id=drive_id,
                        )
                        new_shared_tokens[drive_id] = token
                        logger.info(
                            "Discovered new shared drive %s (%s), initialized change token",
                            drive.get("name"),
                            drive_id,
                        )
                    except Exception as exc:
                        logger.warning(
                            "Failed to initialize token for new shared drive %s: %s",
                            drive_id,
                            exc,
                        )

            # 4. Update watermark with new page tokens
            updated_watermark: dict[str, Any] = {
                "my_drive_token": result._my_drive_token  # type: ignore[attr-defined]
                if hasattr(result, "_my_drive_token")
                else my_drive_token,
                "shared_drive_tokens": new_shared_tokens,
                "synced_at": datetime.now(UTC).isoformat(),
            }
            # Update shared drive tokens from change processing
            if hasattr(result, "_shared_drive_tokens"):
                updated_watermark["shared_drive_tokens"].update(
                    result._shared_drive_tokens  # type: ignore[attr-defined]
                )
            result.new_watermark = json.dumps(updated_watermark)

        except ExternalServiceError:
            raise
        except Exception as exc:
            logger.error("Google Drive incremental sync failed: %s", exc)
            if result.errors is None:
                result.errors = []
            result.errors.append(str(exc))

        result.documents = documents

        logger.info(
            "Google Drive incremental sync complete: found=%s processed=%s failed=%s",
            result.items_found,
            result.items_processed,
            result.items_failed,
        )

        return result

    async def _process_changes(
        self,
        access_token: str,
        page_token: str,
        result: SyncResult,
        documents: list[ConnectorDocument],
        *,
        drive_id: str | None,
        drive_label: str,
    ) -> None:
        """Process all pages of changes for a drive (My Drive or shared).

        For each change:
        - If removed=True, record the deletion.
        - If removed=False, fetch the full file metadata and download content.

        Updates the result's internal token tracking for the watermark.
        """
        current_token = page_token
        latest_token = page_token

        while True:
            data = await self._fetch_changes(
                access_token,
                current_token,
                drive_id=drive_id,
            )
            changes = data.get("changes", [])

            for change in changes:
                result.items_found += 1
                is_removed = change.get("removed", False)
                file_id = change.get("fileId", "")

                if is_removed:
                    logger.info(
                        "File %s removed in %s",
                        file_id,
                        drive_label,
                    )
                    result.items_processed += 1
                    continue

                file_data = change.get("file")
                if not file_data:
                    result.items_failed += 1
                    if result.errors is None:
                        result.errors = []
                    result.errors.append(
                        f"Change for file {file_id} in {drive_label} missing file data"
                    )
                    continue

                # Skip folders
                if file_data.get("mimeType") == GOOGLE_FOLDER_MIME:
                    continue

                try:
                    doc = await self._process_file(access_token, file_data)
                    documents.append(doc)
                    result.items_processed += 1
                except Exception as exc:
                    logger.warning(
                        "Failed to process changed file %s in %s: %s",
                        file_id,
                        drive_label,
                        exc,
                    )
                    result.items_failed += 1
                    if result.errors is None:
                        result.errors = []
                    result.errors.append(f"Changed file {file_id} in {drive_label}: {exc}")

            # Track the latest token for watermark updates
            new_start_token = data.get("newStartPageToken")
            if new_start_token:
                latest_token = new_start_token

            next_token = data.get("nextPageToken")
            if next_token:
                current_token = next_token
            else:
                break

        # Store the latest token on the result for watermark construction
        if drive_id is None:
            result._my_drive_token = latest_token  # type: ignore[attr-defined]
        else:
            if not hasattr(result, "_shared_drive_tokens"):
                result._shared_drive_tokens = {}  # type: ignore[attr-defined]
            result._shared_drive_tokens[drive_id] = latest_token  # type: ignore[attr-defined]

    async def _process_file(
        self,
        access_token: str,
        file_data: dict[str, Any],
    ) -> ConnectorDocument:
        """Process a single file: extract metadata and download content."""
        mime_type = file_data.get("mimeType", "")
        file_id = file_data["id"]

        content = ""
        if _is_exportable(mime_type) or _is_downloadable_text(mime_type):
            # Check size limit for non-Google files
            size = file_data.get("size")
            if size and int(size) > MAX_DOWNLOAD_SIZE_BYTES:
                logger.info(
                    "Skipping content download for large file %s (%s bytes)",
                    file_id,
                    size,
                )
            else:
                content = await self._download_content(access_token, file_id, mime_type)

        return _file_to_document(file_data, content)

    # ------------------------------------------------------------------
    # Webhooks (Google Cloud Pub/Sub)
    # ------------------------------------------------------------------

    def verify_webhook_signature(self, payload: bytes, signature: str, secret: str) -> bool:
        """Verify a Google Cloud Pub/Sub push message via JWT RS256 signature.

        Uses PyJWT to cryptographically verify the JWT signature against
        Google's public keys fetched from the JWKS endpoint.
        """
        if not signature:
            return False

        token = signature
        if signature.lower().startswith("bearer "):
            token = signature[7:]

        import jwt as _jwt

        try:
            header = _jwt.get_unverified_header(token)
            kid = header.get("kid")
            if not kid:
                logger.warning("Pub/Sub JWT missing key ID (kid)")
                return False

            public_keys = _fetch_google_public_keys()
            public_key = public_keys.get(kid)
            if not public_key:
                logger.warning("No matching public key for JWT kid: %s", kid)
                return False

            audience = secret if secret else None
            verified = _jwt.decode(
                token,
                public_key,
                algorithms=["RS256"],
                audience=audience,
                options={
                    "verify_signature": True,
                    "require": ["exp", "iss"],
                    "verify_exp": True,
                },
            )

            valid_issuers = {"https://accounts.google.com", "accounts.google.com"}
            if verified.get("iss") not in valid_issuers:
                logger.warning("Invalid Pub/Sub JWT issuer: %s", verified.get("iss"))
                return False

            email = verified.get("email", "")
            if email and not email.endswith("@gserviceaccount.com"):
                logger.warning("Unexpected JWT email claim: %s", email)
                return False

            return True

        except _jwt.ExpiredSignatureError:
            logger.warning("Pub/Sub JWT has expired")
            return False
        except _jwt.InvalidTokenError as exc:
            logger.warning("Pub/Sub JWT signature verification failed: %s", exc)
            return False
        except Exception as exc:
            logger.warning("Pub/Sub JWT verification error: %s", exc)
            return False

    async def process_webhook(self, payload: dict[str, Any], headers: dict[str, str]) -> SyncResult:
        """Process a Google Cloud Pub/Sub push notification.

        Pub/Sub messages arrive as:
        {
            "message": {
                "attributes": {"key": "value"},
                "data": "<base64-encoded>",
                "messageId": "...",
                "publishTime": "..."
            },
            "subscription": "projects/.../subscriptions/..."
        }

        For Drive change notifications, the message data contains the
        change type and user info. We record the notification and trigger
        an incremental sync.
        """
        result = SyncResult()

        message = payload.get("message")
        if not message:
            result.errors = ["Pub/Sub payload missing 'message' field"]
            result.items_failed = 1
            return result

        message_id = message.get("messageId", "unknown")
        publish_time = message.get("publishTime")

        # Decode the message data
        data_b64 = message.get("data", "")
        try:
            data_bytes = base64.b64decode(data_b64)
            notification = json.loads(data_bytes) if data_bytes else {}
        except (ValueError, json.JSONDecodeError) as exc:
            logger.warning("Failed to decode Pub/Sub message data: %s", exc)
            notification = {}

        # Extract notification details
        # Drive push notifications contain: kind, id, changes (list)
        changes = notification.get("changes", [])
        notification_kind = notification.get("kind", "")

        if changes:
            result.items_found = len(changes)
            for change in changes:
                change_type = change.get("type", "unknown")
                file_id = change.get("fileId", "")
                logger.info(
                    "Drive notification: type=%s fileId=%s messageId=%s",
                    change_type,
                    file_id,
                    message_id,
                )
                result.items_processed += 1
        elif notification_kind:
            # Single-item notification (some notification formats)
            result.items_found = 1
            result.items_processed = 1
            logger.info(
                "Drive notification: kind=%s messageId=%s",
                notification_kind,
                message_id,
            )
        else:
            # Generic notification — trigger incremental sync
            result.items_found = 1
            result.items_processed = 1
            logger.info(
                "Drive Pub/Sub notification received: messageId=%s subscription=%s",
                message_id,
                payload.get("subscription", "unknown"),
            )

        # Store metadata for downstream processing
        result._webhook_message_id = message_id  # type: ignore[attr-defined]
        result._webhook_publish_time = publish_time  # type: ignore[attr-defined]
        result._webhook_subscription = payload.get("subscription")  # type: ignore[attr-defined]

        return result

    # ------------------------------------------------------------------
    # Utility
    # ------------------------------------------------------------------

    @property
    def connector_type(self) -> str:
        """Return the connector type identifier."""
        return "google_drive"

    @property
    def rate_limit_config(self) -> dict[str, Any]:
        """Return rate limit configuration.

        Google Drive API default quota: 1,000 requests per 100 seconds
        per project (10 requests/second). Per-user limit is higher but
        we use the conservative project-level default.
        """
        return {
            "requests_per_second": GOOGLE_DRIVE_RATE_LIMIT_RPS,
            "max_retries": 3,
            "backoff_base": 2,
        }

    @staticmethod
    def default_config() -> dict[str, Any]:
        """Return default Google Drive connector configuration."""
        return {
            "client_id": "",
            "client_secret": "",
            "scope": GOOGLE_DRIVE_SCOPE,
            "page_size": GOOGLE_DRIVE_PAGE_SIZE,
            "sync_shared_drives": True,
            "sync_content": True,
            "max_download_size_bytes": MAX_DOWNLOAD_SIZE_BYTES,
            "exclude_trashed": True,
        }
