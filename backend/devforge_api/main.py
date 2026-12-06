from __future__ import annotations

import json
import logging
import sqlite3
import time
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from devforge_api.auth import (
    AuthenticationRejected,
    AuthenticationThrottled,
    AuthService,
)
from devforge_api.config import Settings
from devforge_api.github import github_branches, github_repositories, github_status
from devforge_api.models import (
    Approval,
    ApprovalCreate,
    ApprovalDecision,
    ApprovalStatus,
    Artifact,
    ArtifactPreview,
    AuditEvent,
    AuthLogin,
    AuthStatus,
    GitHubBranch,
    GitHubRepository,
    GitHubStatus,
    ServiceStatus,
    Task,
    TaskCancel,
    TaskCreate,
    Workspace,
    WorkspaceCreate,
)
from devforge_api.runtime import AgentRuntime, OpenHandsRuntime
from devforge_api.store import Store

LOGGER = logging.getLogger("devforge_api")


def _structured_request_log(
    correlation_id: str,
    method: str,
    path: str,
    status_code: int,
    duration_ms: float,
) -> None:
    LOGGER.info(
        json.dumps(
            {
                "correlation_id": correlation_id,
                "method": method,
                "path": path,
                "status": status_code,
                "duration_ms": round(duration_ms, 3),
            },
            separators=(",", ":"),
        )
    )


def create_app(
    settings: Settings | None = None,
    runtime: AgentRuntime | None = None,
) -> FastAPI:
    configured = settings or Settings.from_environment()
    store = Store(configured.data_dir, configured.database_path, configured.workspaces_dir)
    agent_runtime = runtime or OpenHandsRuntime(store)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        store.initialize()
        application.state.auth = AuthService(
            store,
            configured.auth_password,
            configured.auth_session_ttl_seconds,
        )
        yield

    app = FastAPI(
        title="DEVFORGE AI",
        version="0.1.0",
        description=(
            "Local-first coding workbench API backed by a separately isolated "
            "OpenHands worker."
        ),
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(configured.cors_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )
    app.state.store = store
    app.state.auth = None
    app.state.runtime = agent_runtime

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, error: Exception):
        LOGGER.exception(
            json.dumps(
                {
                    "correlation_id": request.headers.get("x-correlation-id")
                    or str(uuid4()),
                    "method": request.method,
                    "path": request.url.path,
                    "error_type": type(error).__name__,
                },
                separators=(",", ":"),
            )
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal server error"},
        )

    @app.middleware("http")
    async def authenticate_api_requests(request: Request, call_next):
        if not request.url.path.startswith("/api/v1/") or request.method == "OPTIONS":
            response = await call_next(request)
            correlation_id = str(uuid4())
            response.headers["X-Correlation-ID"] = correlation_id
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
            response.headers["Cache-Control"] = "no-store"
            return response

        correlation_header = request.headers.get("x-correlation-id")
        correlation_id = (
            correlation_header[:128]
            if correlation_header and correlation_header.isascii()
            else str(uuid4())
        )
        started = time.monotonic()

        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > configured.max_request_body_bytes:
                    response = JSONResponse(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        content={"detail": "Request body too large"},
                        headers={"X-Correlation-ID": correlation_id},
                    )
                else:
                    response = None
            except ValueError:
                response = JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content={"detail": "Invalid Content-Length"},
                    headers={"X-Correlation-ID": correlation_id},
                )
        else:
            response = None

        if response is not None:
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
            response.headers["Cache-Control"] = "no-store"
            _structured_request_log(
                correlation_id,
                request.method,
                request.url.path,
                response.status_code,
                (time.monotonic() - started) * 1000,
            )
            return response

        if request.method not in {"GET", "HEAD"}:
            origin = request.headers.get("origin")
            if origin not in configured.cors_origins:
                return JSONResponse(
                    status_code=status.HTTP_403_FORBIDDEN,
                    content={"detail": "Request origin is not allowed"},
                )

        path = request.url.path
        if path in {
            "/api/v1/health",
            "/api/v1/auth/session",
            "/api/v1/auth/login",
            "/api/v1/auth/logout",
        }:
            response = await call_next(request)

        else:
            auth: AuthService | None = request.app.state.auth
            token = request.cookies.get("devforge_session")
            if auth is None or not auth.is_authenticated(token):
                response = JSONResponse(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    content={"detail": "Authentication required"},
                )
            else:
                response = await call_next(request)

        response.headers["X-Correlation-ID"] = correlation_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Cache-Control"] = "no-store"
        _structured_request_log(
            correlation_id,
            request.method,
            request.url.path,
            response.status_code,
            (time.monotonic() - started) * 1000,
        )
        return response

    @app.get("/api/v1/health", response_model=ServiceStatus, tags=["system"])
    def health(request: Request) -> ServiceStatus:
        availability = request.app.state.runtime.availability()
        return ServiceStatus(
            status="ok",
            agent=availability,
            browser_use="deferred",
        )

    @app.get("/api/v1/auth/session", response_model=AuthStatus, tags=["authentication"])
    def auth_session(request: Request) -> AuthStatus:
        auth: AuthService = request.app.state.auth
        return AuthStatus(
            authenticated=auth.is_authenticated(
                request.cookies.get("devforge_session")
            )
        )

    @app.post("/api/v1/auth/login", response_model=AuthStatus, tags=["authentication"])
    def login(body: AuthLogin, request: Request, response: Response) -> AuthStatus:
        auth: AuthService = request.app.state.auth
        try:
            token, expires_at = auth.login(body.password)
        except AuthenticationThrottled as error:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Login temporarily unavailable; wait before trying again",
                headers={"Retry-After": "900"},
            ) from error
        except AuthenticationRejected as error:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid password",
            ) from error
        response.set_cookie(
            "devforge_session",
            token,
            max_age=configured.auth_session_ttl_seconds,
            expires=expires_at,
            path="/api/v1",
            secure=configured.auth_cookie_secure,
            httponly=True,
            samesite="strict",
        )
        return AuthStatus(authenticated=True)

    @app.post("/api/v1/auth/logout", response_model=AuthStatus, tags=["authentication"])
    def logout(request: Request, response: Response) -> AuthStatus:
        auth: AuthService = request.app.state.auth
        auth.logout(request.cookies.get("devforge_session"))
        response.delete_cookie(
            "devforge_session",
            path="/api/v1",
            secure=configured.auth_cookie_secure,
            httponly=True,
            samesite="strict",
        )
        return AuthStatus(authenticated=False)

    @app.get("/api/v1/workspaces", response_model=list[Workspace], tags=["workspaces"])
    def list_workspaces(request: Request) -> list[Workspace]:
        return request.app.state.store.list_workspaces()

    @app.post(
        "/api/v1/workspaces",
        response_model=Workspace,
        status_code=status.HTTP_201_CREATED,
        tags=["workspaces"],
    )
    def create_workspace(body: WorkspaceCreate, request: Request) -> Workspace:
        try:
            return request.app.state.store.create_workspace(body.name.strip())
        except OSError as error:
            raise HTTPException(
                status_code=500, detail="Workspace storage could not be created"
            ) from error

    @app.get("/api/v1/workspaces/{workspace_id}", response_model=Workspace, tags=["workspaces"])
    def get_workspace(workspace_id: UUID, request: Request) -> Workspace:
        workspace = request.app.state.store.get_workspace(workspace_id)
        if workspace is None:
            raise HTTPException(status_code=404, detail="Workspace not found")
        return workspace

    @app.get("/api/v1/tasks", response_model=list[Task], tags=["tasks"])
    def list_tasks(request: Request, workspace_id: UUID | None = None) -> list[Task]:
        return request.app.state.store.list_tasks(workspace_id)

    @app.post(
        "/api/v1/tasks",
        response_model=Task,
        status_code=status.HTTP_201_CREATED,
        tags=["tasks"],
    )
    def create_task(body: TaskCreate, request: Request) -> Task:
        if request.app.state.store.get_workspace(body.workspace_id) is None:
            raise HTTPException(status_code=404, detail="Workspace not found")
        auth: AuthService | None = request.app.state.auth
        token = request.cookies.get("devforge_session")
        if auth is None or not auth.is_authenticated(token):
            raise HTTPException(status_code=401, detail="Authentication required")
        if body.idempotency_key is not None:
            existing = request.app.state.store.find_task_by_idempotency_key(
                body.idempotency_key
            )
            if existing is not None:
                return existing
        try:
            allowed, retry_after = request.app.state.store.consume_rate_limit(
                scope="task_submission",
                identity_key=auth.token_digest(token),
                limit=configured.task_submission_limit,
                window_seconds=configured.task_submission_window_seconds,
            )
        except Exception as error:
            raise HTTPException(
                status_code=500,
                detail="Submission rate limit could not be checked",
            ) from error
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail="Task submission limit exceeded",
                headers={"Retry-After": str(retry_after)},
            )
        availability = request.app.state.runtime.availability()
        if (
            not availability.available
            or not request.app.state.store.worker_is_available()
        ):
            raise HTTPException(
                status_code=503,
                detail=availability.reason or "OpenHands worker is unavailable",
            )
        try:
            return request.app.state.store.create_queued_task(
                body.workspace_id,
                body.prompt.strip(),
                idempotency_key=body.idempotency_key,
            )
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
            raise HTTPException(
                status_code=500,
                detail="Task could not be persisted",
            ) from error

    @app.get("/api/v1/tasks/{task_id}", response_model=Task, tags=["tasks"])
    def get_task(task_id: UUID, request: Request) -> Task:
        task = request.app.state.store.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found")
        return task

    @app.post("/api/v1/tasks/{task_id}/cancel", response_model=Task, tags=["tasks"])
    def cancel_task(task_id: UUID, body: TaskCancel, request: Request) -> Task:
        try:
            task = request.app.state.store.cancel_task(task_id, body.reason)
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found")
        return task

    @app.get("/api/v1/approvals", response_model=list[Approval], tags=["approvals"])
    def list_approvals(
        request: Request, approval_status: ApprovalStatus | None = None
    ) -> list[Approval]:
        return request.app.state.store.list_approvals(approval_status)

    @app.post(
        "/api/v1/tasks/{task_id}/approvals",
        response_model=Approval,
        status_code=status.HTTP_201_CREATED,
        tags=["approvals"],
    )
    def create_approval(
        task_id: UUID, body: ApprovalCreate, request: Request
    ) -> Approval:
        try:
            return request.app.state.store.create_approval(task_id, body.action)
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    @app.post(
        "/api/v1/approvals/{approval_id}/decision",
        response_model=Approval,
        tags=["approvals"],
    )
    def decide_approval(
        approval_id: int, body: ApprovalDecision, request: Request
    ) -> Approval:
        try:
            approval = request.app.state.store.decide_approval(
                approval_id, body.decision
            )
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        if approval is None:
            raise HTTPException(status_code=404, detail="Approval not found")
        return approval

    @app.get(
        "/api/v1/tasks/{task_id}/audit",
        response_model=list[AuditEvent],
        tags=["audit"],
    )
    def list_task_audit(task_id: UUID, request: Request) -> list[AuditEvent]:
        try:
            return request.app.state.store.list_audit_events(task_id)
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @app.get(
        "/api/v1/tasks/{task_id}/artifacts",
        response_model=list[Artifact],
        tags=["artifacts"],
    )
    def list_artifacts(task_id: UUID, request: Request) -> list[Artifact]:
        try:
            return request.app.state.store.list_artifacts(task_id)
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @app.get(
        "/api/v1/artifacts/{artifact_id}/preview",
        response_model=ArtifactPreview,
        tags=["artifacts"],
    )
    def preview_artifact(artifact_id: UUID, request: Request) -> ArtifactPreview:
        try:
            artifact = request.app.state.store.preview_artifact(artifact_id)
        except LookupError as error:
            raise HTTPException(status_code=404, detail="Artifact not found") from error
        except (PermissionError, ValueError, OSError) as error:
            raise HTTPException(status_code=409, detail="Artifact is not available") from error
        if artifact is None:
            raise HTTPException(status_code=404, detail="Artifact not found")
        return artifact

    @app.get("/api/v1/github/status", response_model=GitHubStatus, tags=["github"])
    def github_connection_status() -> GitHubStatus:
        return GitHubStatus.model_validate(github_status())

    @app.get(
        "/api/v1/github/repositories",
        response_model=list[GitHubRepository],
        tags=["github"],
    )
    def github_repository_list() -> list[GitHubRepository]:
        return [
            GitHubRepository.model_validate(repository)
            for repository in github_repositories()
        ]

    @app.get(
        "/api/v1/github/repositories/{owner}/{repo}/branches",
        response_model=list[GitHubBranch],
        tags=["github"],
    )
    def github_repository_branches(owner: str, repo: str) -> list[GitHubBranch]:
        try:
            branches = github_branches(owner, repo)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        return [GitHubBranch.model_validate(branch) for branch in branches]

    return app


app = create_app()
