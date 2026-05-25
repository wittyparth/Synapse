"""Tests for connector services, repositories, and routes."""
# ruff: noqa: E712

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest

from app.core.exceptions import NotFoundError, ValidationError
from app.db.models.connector import Connector, ConnectorRun
from app.schemas.connector import ConnectorUpdate
from app.services.connector_service import ConnectorService
from app.services.sync_service import SyncService


@pytest.fixture
def mock_db() -> AsyncMock:
    """Create mock database session."""
    return AsyncMock()


@pytest.fixture
def org_id() -> UUID:
    return uuid4()


@pytest.fixture
def connector_id() -> UUID:
    return uuid4()


@pytest.fixture
def mock_connector(connector_id: UUID, org_id: UUID) -> MagicMock:
    """Create a mock connector model instance."""
    conn = MagicMock(spec=Connector)
    conn.id = connector_id
    conn.organization_id = org_id
    conn.connector_type = "notion"
    conn.display_name = "Test Notion"
    conn.config = {}
    conn.is_connected = False
    conn.access_token = None
    conn.refresh_token = None
    conn.token_expires_at = None
    conn.last_sync_at = None
    conn.last_sync_status = None
    conn.last_error = None
    return conn


@pytest.fixture
def connector_service(mock_db: AsyncMock) -> ConnectorService:
    """Create ConnectorService with mock db."""
    return ConnectorService(mock_db)


class TestConnectorService:
    """Tests for ConnectorService."""

    @pytest.mark.anyio
    async def test_get_connector_success(
        self,
        connector_service: ConnectorService,
        connector_id: UUID,
        org_id: UUID,
        mock_connector: MagicMock,
    ):
        """Test getting a connector by ID successfully."""
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_connector
        connector_service.db.execute.return_value = mock_result

        result = await connector_service.get_connector(connector_id, org_id)

        assert result == mock_connector
        connector_service.db.execute.assert_called_once()

    @pytest.mark.anyio
    async def test_get_connector_not_found(
        self,
        connector_service: ConnectorService,
        connector_id: UUID,
        org_id: UUID,
    ):
        """Test getting a non-existent connector raises NotFoundError."""
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = None
        connector_service.db.execute.return_value = mock_result

        with pytest.raises(NotFoundError):
            await connector_service.get_connector(connector_id, org_id)

    @pytest.mark.anyio
    async def test_initialize_connector(
        self,
        connector_service: ConnectorService,
        org_id: UUID,
    ):
        """Test initializing a new connector."""
        mock_connector = MagicMock(spec=Connector)
        connector_service.db.add.return_value = None
        connector_service.db.flush.return_value = None
        connector_service.db.refresh.return_value = None

        with patch("app.services.connector_service.Connector", return_value=mock_connector):
            result = await connector_service.initialize_connector(
                organization_id=org_id,
                connector_type="notion",
                display_name="My Notion",
            )

            assert result == mock_connector
            connector_service.db.add.assert_called_once()
            connector_service.db.flush.assert_called_once()
            connector_service.db.refresh.assert_called_once()

    @pytest.mark.anyio
    async def test_list_connectors(
        self,
        connector_service: ConnectorService,
        org_id: UUID,
    ):
        """Test listing connectors for an organization."""
        mock_result = MagicMock()
        mock_connectors = [MagicMock(spec=Connector), MagicMock(spec=Connector)]
        mock_result.scalars.return_value.all.return_value = mock_connectors
        connector_service.db.execute.return_value = mock_result

        result = await connector_service.list_connectors(org_id)

        assert len(result) == 2
        connector_service.db.execute.assert_called_once()

    @pytest.mark.anyio
    async def test_disconnect_connector(
        self,
        connector_service: ConnectorService,
        connector_id: UUID,
        org_id: UUID,
        mock_connector: MagicMock,
    ):
        """Test disconnecting a connector clears tokens."""
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_connector
        connector_service.db.execute.return_value = mock_result

        await connector_service.disconnect(connector_id, org_id)

        assert mock_connector.access_token is None
        assert mock_connector.refresh_token is None
        assert mock_connector.token_expires_at is None
        assert mock_connector.is_connected is False
        connector_service.db.flush.assert_called_once()

    @pytest.mark.anyio
    async def test_start_sync_on_disconnected_connector_raises(
        self,
        connector_service: ConnectorService,
        connector_id: UUID,
        org_id: UUID,
        mock_connector: MagicMock,
    ):
        """Test starting sync on a disconnected connector raises ValidationError."""
        mock_connector.is_connected = False
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = mock_connector
        connector_service.db.execute.return_value = mock_result

        with pytest.raises(ValidationError, match="not connected"):
            await connector_service.start_sync(connector_id, org_id)


class TestSyncService:
    """Tests for SyncService."""

    @pytest.mark.anyio
    async def test_list_pending_connectors(
        self,
        mock_db: AsyncMock,
        org_id: UUID,
    ):
        """Test listing pending connectors returns only connected ones."""
        mock_result = MagicMock()
        mock_connectors = [
            MagicMock(spec=Connector),
            MagicMock(spec=Connector),
        ]
        mock_result.scalars.return_value.all.return_value = mock_connectors
        mock_db.execute.return_value = mock_result

        sync_service = SyncService(mock_db)
        result = await sync_service.list_pending_connectors(org_id)

        assert len(result) == 2

    @pytest.mark.anyio
    async def test_determine_sync_status_completed(self):
        """Test sync status determination for completed sync."""
        from app.services.connectors.base import SyncResult

        sync_service = SyncService(AsyncMock())
        result = SyncResult(items_found=10, items_processed=10, items_failed=0)
        assert sync_service._determine_sync_status(result) == "completed"

    @pytest.mark.anyio
    async def test_determine_sync_status_failed(self):
        """Test sync status determination for failed sync."""
        from app.services.connectors.base import SyncResult

        sync_service = SyncService(AsyncMock())
        result = SyncResult(items_found=5, items_processed=0, items_failed=5)
        assert sync_service._determine_sync_status(result) == "failed"

    @pytest.mark.anyio
    async def test_determine_sync_status_partial(self):
        """Test sync status determination for partial sync."""
        from app.services.connectors.base import SyncResult

        sync_service = SyncService(AsyncMock())
        result = SyncResult(items_found=10, items_processed=8, items_failed=2)
        assert sync_service._determine_sync_status(result) == "partial"
