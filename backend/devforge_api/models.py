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


class ComponentHealth(BaseModel):
    status: str
    detail: str | None = None


class ServiceStatus(BaseModel):
    status: str
    agent: AgentAvailability
    browser_use: str = "deferred"
    database: ComponentHealth
    ollama: ComponentHealth
    openhands: ComponentHealth
    github: ComponentHealth
    execution: ComponentHealth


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


class GitHubCloneRequest(BaseModel):
    workspace_id: UUID
    branch: str = Field(default="main", max_length=100)


class RepositoryAssociationCreate(BaseModel):
    full_name: str = Field(min_length=3, max_length=200)
    default_branch: str = Field(default="main", max_length=100)
    branch: str = Field(default="main", max_length=100)


class RepositoryAssociation(BaseModel):
    id: UUID
    workspace_id: UUID
    full_name: str
    default_branch: str
    branch: str
    local_path: str | None
    created_at: datetime


class InvestigationCreate(BaseModel):
    workspace_id: UUID
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=10_000)


class Investigation(BaseModel):
    id: UUID
    workspace_id: UUID
    title: str
    description: str
    status: str
    created_at: datetime
    updated_at: datetime


class PatchCreate(BaseModel):
    base_revision: str = Field(min_length=1, max_length=128)
    diff_text: str = Field(min_length=1, max_length=5_000_000)


class PatchRevision(BaseModel):
    id: UUID
    task_id: UUID
    workspace_id: UUID
    base_revision: str
    sha256: str
    diff_text: str
    approval_status: str
    approved_by: str | None
    approved_at: datetime | None
    applied_status: str
    created_at: datetime


class PatchApproval(BaseModel):
    decision: ApprovalStatus


class VerificationResult(BaseModel):
    id: UUID
    patch_id: UUID
    status: str
    command: str
    exit_code: int | None
    output: str | None
    source_actor: str = "untrusted-store"
    created_at: datetime


class VerificationCreate(BaseModel):
    status: str = Field(pattern=r"^(PASS|FAIL|TIMEOUT|CANCELLED|BLOCKED)$")
    command: str = Field(min_length=1, max_length=2000)
    exit_code: int | None = Field(default=None, ge=-128, le=255)
    output: str | None = Field(default=None, max_length=100_000)


class VerificationRequestCreate(BaseModel):
    command: str = Field(min_length=1, max_length=2000)


class VerificationRequest(BaseModel):
    id: str
    patch_id: str
    command: str
    status: str
    created_at: str
