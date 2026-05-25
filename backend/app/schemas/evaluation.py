"""Evaluation harness schemas."""

from typing import Any
from uuid import UUID

from pydantic import Field

from app.schemas.base import BaseSchema, TimestampSchema

# --- EvaluationRun ---


class EvaluationRunBase(BaseSchema):
    """Base evaluation run schema."""

    run_name: str | None = Field(default=None, max_length=256)
    eval_type: str = Field(max_length=50)
    agent_version: str | None = Field(default=None, max_length=50)
    model_name: str | None = Field(default=None, max_length=100)
    dataset_size: int = 0
    metrics: dict[str, Any] = Field(default_factory=dict)
    triggered_by: str = Field(default="manual", max_length=50)


class EvaluationRunCreate(EvaluationRunBase):
    """Schema for creating an evaluation run."""

    organization_id: UUID


class EvaluationRunUpdate(BaseSchema):
    """Schema for updating an evaluation run."""

    run_name: str | None = Field(default=None, max_length=256)
    eval_type: str | None = Field(default=None, max_length=50)
    agent_version: str | None = Field(default=None, max_length=50)
    model_name: str | None = Field(default=None, max_length=100)
    dataset_size: int | None = None
    metrics: dict[str, Any] | None = None
    triggered_by: str | None = Field(default=None, max_length=50)


class EvaluationRunRead(EvaluationRunBase, TimestampSchema):
    """Schema for reading an evaluation run."""

    id: UUID
    organization_id: UUID
    commit_hash: str | None = None


# --- EvaluationResult ---


class EvaluationResultBase(BaseSchema):
    """Base evaluation result schema."""

    question: str
    ground_truth: str | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)
    passed: bool | None = None
    latency_ms: int | None = None


class EvaluationResultCreate(EvaluationResultBase):
    """Schema for creating an evaluation result."""

    evaluation_run_id: UUID


class EvaluationResultUpdate(BaseSchema):
    """Schema for updating an evaluation result."""

    question: str | None = None
    ground_truth: str | None = None
    metrics: dict[str, Any] | None = None
    passed: bool | None = None
    latency_ms: int | None = None


class EvaluationResultRead(EvaluationResultBase, TimestampSchema):
    """Schema for reading an evaluation result."""

    id: UUID
    evaluation_run_id: UUID
    generated_answer: str | None = None
    contexts: list = Field(default_factory=list)
    token_count: int | None = None
