import pytest
from uuid import uuid4
from sqlmodel import SQLModel, select, create_engine, Session
from sqlalchemy import update, text

from app.db.models.connector import Connector
from app.services.token_encryption import get_token_encryption_service

def test_connector_encryption_at_rest():
    # Setup in-memory synchronous SQLite engine
    engine = create_engine("sqlite:///:memory:")
    
    # Create ONLY the connectors table to bypass other models using Postgres-specific types (e.g. JSONB)
    Connector.__table__.create(bind=engine)
        
    org_id = uuid4()
    plain_access = "my-access-token-xyz"
    plain_refresh = "my-refresh-token-abc"
    
    # Insert a connector
    with Session(engine) as session:
        conn_model = Connector(
            organization_id=org_id,
            connector_type="github",
            display_name="My GitHub",
            access_token=plain_access,
            refresh_token=plain_refresh,
            is_connected=True,
        )
        session.add(conn_model)
        session.commit()
        connector_id = conn_model.id

    # Retrieve using raw SQL to bypass SQLAlchemy type decorators and verify actual storage is encrypted
    with engine.connect() as conn:
        result = conn.execute(
            text("SELECT access_token, refresh_token FROM connectors")
        )
        row = result.fetchone()
        assert row is not None
        db_access_token = row[0]
        db_refresh_token = row[1]
        
        # Verify the tokens stored in the database are encrypted and NOT the plaintext
        assert db_access_token != plain_access
        assert db_refresh_token != plain_refresh
        
        # Verify they look like Fernet encrypted tokens
        service = get_token_encryption_service()
        assert service.is_encrypted(db_access_token)
        assert service.is_encrypted(db_refresh_token)
        
    # Query using SQLModel session to verify transparent decryption
    with Session(engine) as session:
        stmt = select(Connector).where(Connector.id == connector_id)
        res = session.execute(stmt)
        conn_loaded = res.scalar_one()
        
        # Verify transparent decryption works
        assert conn_loaded.access_token == plain_access
        assert conn_loaded.refresh_token == plain_refresh

    # Verify fallback: if we insert a legacy plaintext token, it loads fine
    # Let's insert a legacy token by using raw SQL update (so the Python TypeDecorator is bypassed)
    with engine.connect() as conn:
        conn.execute(
            update(Connector)
            .where(Connector.id == connector_id)
            .values(access_token="legacy-plain-text")
        )
        conn.commit()

    # Query using SQLModel session
    with Session(engine) as session:
        stmt = select(Connector).where(Connector.id == connector_id)
        res = session.execute(stmt)
        conn_loaded = res.scalar_one()
        
        # Verify fallback loaded the legacy plaintext token verbatim
        assert conn_loaded.access_token == "legacy-plain-text"
