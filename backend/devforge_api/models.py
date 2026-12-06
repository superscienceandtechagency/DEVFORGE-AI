from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TaskStatus(StrEnum):
    BLOCKED = "blocked"
    QUEUED = "queued"
    STARTING = "starting"
    RUNNING = "running"
    VERIFYING = "verifying"
    REVIEW = "review"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


class ApprovalAction(StrEnum):
    FILE_WRITE = "file_write"
    COMMAND_EXECUTION = "command_execution"
    NETWORK_ACCESS = "network_access"
    EXTERNAL_SIDE_EFFECT = "external_side_effect"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class AgentAvailability(BaseModel):
    available: bool
    provider: str
    model: str
    reason: str | None = None


class ServiceStatus(BaseModel):
    status: str
    agent: AgentAvailability
    browser_use: str = "deferred"


class AuthLogin(BaseModel):
    password: str = Field(min_length=1, max_length=512)


class AuthStatus(BaseModel):
    authenticated: bool


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9][A-Za-z0-9 _.-]*$")


class Workspace(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    created_at: datetime
    task_count: int = 0


class TaskCreate(BaseModel):
    workspace_id: UUID
    prompt: str = Field(min_length=1, max_length=10_000)
    idempotency_key: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9._-]+$",
    )

    @field_validator("prompt")
    @classmethod
    def prompt_must_contain_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Task description must contain non-whitespace text")
        return value


class TaskEvent(BaseModel):
    id: int
    kind: str
    message: str
    metadata: dict[str, str] = Field(default_factory=dict)
    created_at: datetime


class Task(BaseModel):
    id: UUID
    workspace_id: UUID
    prompt: str
    status: TaskStatus
    outcome: str | None
    error: str | None
    created_at: datetime
    updated_at: datetime
    events: list[TaskEvent] = Field(default_factory=list)


class TaskCancel(BaseModel):
    reason: str = Field(default="Cancelled by user", min_length=1, max_length=200)


class ApprovalCreate(BaseModel):
    action: ApprovalAction


class ApprovalDecision(BaseModel):
    decision: ApprovalStatus

    @field_validator("decision")
    @classmethod
    def decision_must_be_final(cls, value: ApprovalStatus) -> ApprovalStatus:
        if value is ApprovalStatus.PENDING:
            raise ValueError("A decision must be approved or rejected")
        return value


class Approval(BaseModel):
    id: int
    task_id: UUID
    action: ApprovalAction
    status: ApprovalStatus
    created_at: datetime
    decided_at: datetime | None
    decided_by: str | None


class Artifact(BaseModel):
    id: UUID
    task_id: UUID
    workspace_id: UUID
    relative_path: str
    media_type: str
    size_bytes: int
    sha256: str
    created_at: datetime


class ArtifactPreview(Artifact):
    content: str


class AuditEvent(BaseModel):
    id: int
    task_id: UUID
    operation: str
    actor: str
    result: str
    created_at: datetime


class GitHubStatus(BaseModel):
    connected: bool
    host: str
    login: str | None
    reason: str | None


class GitHubRepository(BaseModel):
    full_name: str
    name: str
    owner: str
    private: bool
    default_branch: str | None
    url: str
    updated_at: str


class GitHubBranch(BaseModel):
    name: str
    protected: bool
