"""Evaluation models for RAG and agent eval harness."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Text, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlmodel import Field, SQLModel


class EvaluationRun(SQLModel, table=True):
    """A single eval suite execution."""

    __tablename__ = "evaluation_runs"

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        sa_column=Column(PG_UUID(as_uuid=True), primary_key=True),
    )
    organization_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        )
    )
    run_name: str | None = Field(default=None, max_length=256)
    # What's being evaluated
    eval_type: str = Field(
        max_length=50
    )  # rag_retrieval|rag_generation|agent_query|agent_conflict|agent_consolidation
    agent_version: str | None = Field(default=None, max_length=50)
    model_name: str | None = Field(default=None, max_length=100)
    # Results
    dataset_size: int = Field(default=0)
    metrics: dict[str, Any] = Field(default={}, sa_column=Column(Text, default="{}"))
    # Source
    triggered_by: str = Field(default="manual", max_length=50)  # manual|ci_cd|scheduled
    commit_hash: str | None = Field(default=None, max_length=64)
    # Audit
    created_at: datetime = Field(
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now(), "nullable": False},
    )

    def __repr__(self) -> str:
        return f"<EvaluationRun(id={self.id}, type={self.eval_type}, dataset={self.dataset_size})>"


class EvaluationResult(SQLModel, table=True):
    """Per-question evaluation result."""

    __tablename__ = "evaluation_results"

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        sa_column=Column(PG_UUID(as_uuid=True), primary_key=True),
    )
    evaluation_run_id: uuid.UUID = Field(
        sa_column=Column(
            PG_UUID(as_uuid=True),
            ForeignKey("evaluation_runs.id", ondelete="CASCADE"),
            nullable=False,
        )
    )
    question: str = Field(sa_column=Column(Text, nullable=False))
    ground_truth: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    generated_answer: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    contexts: list[str] = Field(default=[], sa_column=Column(Text, default="[]"))
    # Metrics
    metrics: dict[str, Any] = Field(default={}, sa_column=Column(Text, default="{}"))
    passed: bool | None = Field(default=None, sa_type=Boolean)
    latency_ms: int | None = Field(default=None)
    token_count: int | None = Field(default=None)
    # Audit
    created_at: datetime = Field(
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": func.now(), "nullable": False},
    )

    def __repr__(self) -> str:
        return (
            f"<EvaluationResult(id={self.id}, run={self.evaluation_run_id}, passed={self.passed})>"
        )
