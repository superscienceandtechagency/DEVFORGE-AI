from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import time
import urllib.error
import urllib.request
from contextlib import asynccontextmanager
from pathlib import Path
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
from devforge_api.github import (
    clone_github_repository,
    github_branches,
    github_repositories,
    github_status,
)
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
    ComponentHealth,
    GitHubBranch,
    GitHubCloneRequest,
    GitHubRepository,
    GitHubStatus,
    Investigation,
    InvestigationCreate,
    PatchApproval,
    PatchCreate,
    PatchRevision,
    RepositoryAssociation,
    RepositoryAssociationCreate,
    ServiceStatus,
    Task,
    TaskCancel,
    TaskCreate,
    VerificationCreate,
    VerificationRequest,
    VerificationRequestCreate,
    VerificationResult,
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
        store: Store = request.app.state.store
        database_ok = store.database_is_available()

        ollama_status = "unavailable"
        ollama_detail = "Ollama proxy did not respond"
        try:
            with urllib.request.urlopen(
                "http://ollama-proxy:11434/api/tags",
                timeout=2,
            ) as response:
                payload = json.loads(response.read().decode("utf-8"))
            models = payload.get("models", []) if isinstance(payload, dict) else []
            model_names = {
                str(model.get("name"))
                for model in models
                if isinstance(model, dict) and model.get("name")
            }
            if "qwen2.5-coder:7b" in model_names:
                ollama_status = "available"
                ollama_detail = "Ollama proxy reports qwen2.5-coder:7b"
            else:
                ollama_detail = "qwen2.5-coder:7b was not reported"
        except (OSError, TimeoutError, urllib.error.URLError, json.JSONDecodeError):
            pass

        worker_available = store.worker_is_available()
        github_status_payload = github_status()
        github_connected = bool(github_status_payload.get("connected"))
        active_count = store.active_execution_count()
        return ServiceStatus(
            status="ok",
            agent=availability,
            browser_use="deferred",
            database=ComponentHealth(
                status="available" if database_ok else "unavailable",
                detail=(
                    "SQLite integrity check passed"
                    if database_ok
                    else "SQLite integrity check failed"
                ),
            ),
            ollama=ComponentHealth(
                status=ollama_status,
                detail=ollama_detail,
            ),
            openhands=ComponentHealth(
                status="available" if worker_available else "unavailable",
                detail=(
                    "Fresh worker heartbeat"
                    if worker_available
                    else "No fresh worker heartbeat"
                ),
            ),
            github=ComponentHealth(
                status="connected" if github_connected else "unavailable",
                detail=(
                    None
                    if github_connected
                    else str(github_status_payload.get("reason") or "Not connected")
                ),
            ),
            execution=ComponentHealth(
                status="active" if active_count else "idle",
                detail=f"{active_count} active task(s)",
            ),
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
                approval_id,
                body.decision,
                actor="authenticated-local-operator",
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

    @app.post(
        "/api/v1/investigations",
        response_model=Investigation,
        status_code=status.HTTP_201_CREATED,
        tags=["investigations"],
    )
    def create_investigation(body: InvestigationCreate) -> Investigation:
        try:
            return app.state.store.create_investigation(
                body.workspace_id,
                body.title.strip(),
                body.description.strip(),
            )
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except (OSError, sqlite3.Error, ValueError) as error:
            raise HTTPException(
                status_code=500,
                detail="Investigation could not be persisted",
            ) from error

    @app.get(
        "/api/v1/investigations",
        response_model=list[Investigation],
        tags=["investigations"],
    )
    def list_investigations(workspace_id: UUID | None = None) -> list[Investigation]:
        return app.state.store.list_investigations(workspace_id)

    @app.post(
        "/api/v1/workspaces/{workspace_id}/repositories",
        response_model=RepositoryAssociation,
        status_code=status.HTTP_201_CREATED,
        tags=["repositories"],
    )
    def associate_repository(
        workspace_id: UUID,
        body: RepositoryAssociationCreate,
    ) -> RepositoryAssociation:
        try:
            return app.state.store.associate_repository(
                workspace_id,
                body.full_name.strip(),
                body.default_branch.strip(),
                body.branch.strip(),
            )
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @app.get(
        "/api/v1/workspaces/{workspace_id}/repositories",
        response_model=list[RepositoryAssociation],
        tags=["repositories"],
    )
    def list_repository_associations(workspace_id: UUID) -> list[RepositoryAssociation]:
        if app.state.store.get_workspace(workspace_id) is None:
            raise HTTPException(status_code=404, detail="Workspace not found")
        return app.state.store.list_repository_associations(workspace_id)

    @app.post(
        "/api/v1/tasks/{task_id}/patches",
        response_model=PatchRevision,
        status_code=status.HTTP_201_CREATED,
        tags=["patches"],
    )
    def create_patch(task_id: UUID, body: PatchCreate) -> PatchRevision:
        try:
            return app.state.store.create_patch(
                task_id,
                body.base_revision,
                body.diff_text,
            )
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @app.get(
        "/api/v1/tasks/{task_id}/patches",
        response_model=list[PatchRevision],
        tags=["patches"],
    )
    def list_patches(task_id: UUID) -> list[PatchRevision]:
        if app.state.store.get_task(task_id) is None:
            raise HTTPException(status_code=404, detail="Task not found")
        return app.state.store.list_patches(task_id)

    @app.post(
        "/api/v1/patches/{patch_id}/approval",
        response_model=PatchRevision,
        tags=["patches"],
    )
    def approve_patch(
        patch_id: UUID,
        body: PatchApproval,
        request: Request,
    ) -> PatchRevision:
        try:
            return app.state.store.approve_patch(
                patch_id,
                body.decision.value,
                actor="authenticated-local-operator",
            )
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    @app.post(
        "/api/v1/patches/{patch_id}/apply",
        response_model=PatchRevision,
        tags=["patches"],
        status_code=status.HTTP_202_ACCEPTED,
    )
    def apply_patch(patch_id: UUID) -> PatchRevision:
        try:
            return app.state.store.apply_patch(patch_id)
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except PermissionError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except RuntimeError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error

    @app.post(
        "/api/v1/patches/{patch_id}/verifications/request",
        response_model=VerificationRequest,
        status_code=status.HTTP_202_ACCEPTED,
        tags=["verification"],
    )
    def request_verification(
        patch_id: UUID,
        body: VerificationRequestCreate,
    ) -> VerificationRequest:
        try:
            request = app.state.store.create_verification_request(
                patch_id,
                body.command,
            )
            return VerificationRequest.model_validate(request)
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    @app.post(
        "/api/v1/patches/{patch_id}/verifications",
        response_model=VerificationResult,
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        tags=["verification"],
    )
    def record_verification(
        patch_id: UUID,
        body: VerificationCreate,
    ) -> VerificationResult:
        raise HTTPException(
            status_code=503,
            detail="Verification results can only be recorded by the trusted worker.",
        )

    @app.get(
        "/api/v1/patches/{patch_id}/verifications",
        response_model=list[VerificationResult],
        tags=["verification"],
    )
    def list_verifications(patch_id: UUID) -> list[VerificationResult]:
        try:
            results = app.state.store.list_verifications(patch_id)
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        trusted_results = [
            result
            for result in results
            if result.source_actor == "trusted-worker"
        ]
        if results and not trusted_results:
            raise HTTPException(
                status_code=503,
                detail="Stored verification results cannot be trusted.",
            )
        return trusted_results

    @app.post(
        "/api/v1/github/repositories/{owner}/{repo}/clone",
        response_model=RepositoryAssociation,
        tags=["github"],
    )
    def clone_repository(
        owner: str,
        repo: str,
        body: GitHubCloneRequest,
    ) -> RepositoryAssociation:
        staging: Path | None = None
        completed = False
        try:
            workspace = app.state.store.get_workspace(body.workspace_id)
            if workspace is None:
                raise LookupError("Workspace not found")
            workspace_directory = app.state.store.get_workspace_directory(body.workspace_id)
            target = workspace_directory / "repositories" / repo
            if target.resolve().parent.parent != workspace_directory.resolve():
                raise ValueError("Clone target escapes the managed workspace")
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if target.exists():
                raise FileExistsError("Repository destination already exists")
            staging = target.parent / f".{repo}.clone-{uuid4().hex}"
            clone_github_repository(owner, repo, body.branch, staging)
            if target.exists():
                raise FileExistsError("Repository destination already exists")
            staging.rename(target)
            completed = True
            app.state.store.associate_repository(
                body.workspace_id,
                f"{owner}/{repo}",
                body.branch,
                body.branch,
            )
            return app.state.store.set_repository_local_path(
                body.workspace_id,
                f"{owner}/{repo}",
                target,
            )
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except (ValueError, FileExistsError) as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except TimeoutError as error:
            raise HTTPException(status_code=504, detail=str(error)) from error
        except RuntimeError as error:
            raise HTTPException(status_code=502, detail=str(error)) from error
        finally:
            if not completed and staging is not None:
                if staging.is_symlink():
                    staging.unlink()
                elif staging.exists():
                    shutil.rmtree(staging)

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
