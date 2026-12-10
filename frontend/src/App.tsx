import { useCallback, useEffect, useMemo, useState } from "react";
import {
  api,
  type Approval,
  type Artifact,
  type ArtifactPreview,
  type AuditEvent,
  type GitHubRepository,
  type GitHubStatus,
  type Investigation,
  type PatchRevision,
  type RepositoryAssociation,
  type VerificationResult,
  type ServiceStatus,
  type Task,
  type Workspace,
} from "./api";

type Screen =
  | "overview"
  | "workspaces"
  | "new-task"
  | "history"
  | "task"
  | "artifacts"
  | "approvals"
  | "github"
  | "projects"
  | "investigations"
  | "agents"
  | "code-changes"
  | "verification"
  | "settings"
  | "not-found";

type AuthenticationState = "checking" | "authenticated" | "unauthenticated" | "offline";

const navigation: { id: Screen; label: string; group: string }[] = [
  { id: "overview", label: "Overview", group: "Workspace" },
  { id: "workspaces", label: "Workspaces", group: "Workspace" },
  { id: "new-task", label: "New task", group: "Build" },
  { id: "history", label: "Task history", group: "Build" },
  { id: "artifacts", label: "Artifacts", group: "Review" },
  { id: "approvals", label: "Approvals", group: "Review" },
  { id: "github", label: "GitHub", group: "System" },
  { id: "projects", label: "Projects", group: "Workspace" },
  { id: "investigations", label: "Investigations", group: "Build" },
  { id: "agents", label: "AI Agents", group: "Build" },
  { id: "code-changes", label: "Code Changes", group: "Review" },
  { id: "verification", label: "Verification", group: "Review" },
  { id: "settings", label: "Settings", group: "System" },
];

const screenRoutes: Record<Exclude<Screen, "not-found" | "task">, string> = {
  overview: "/",
  workspaces: "/workspaces",
  "new-task": "/tasks/new",
  history: "/tasks",
  artifacts: "/artifacts",
  approvals: "/approvals",
  github: "/github",
  projects: "/projects",
  investigations: "/investigations",
  agents: "/agents",
  "code-changes": "/code-changes",
  verification: "/verification",
  settings: "/settings",
};

function screenFromLocation(): Screen {
  const path = window.location.pathname.replace(/\/+$/, "") || "/";
  const match = (Object.entries(screenRoutes) as [Exclude<Screen, "not-found" | "task">, string][])
    .find(([, route]) => route === path);
  if (match) return match[0];
  if (/^\/tasks\/[^/]+$/.test(path)) return "task";
  return "not-found";
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(
    new Date(value),
  );
}

function StatusPill({ status }: { status: string }) {
  return <span className={`status-pill status-${status}`}>{status.replaceAll("_", " ")}</span>;
}

export function countActiveExecutions(tasks: Task[]): number {
  return tasks.filter((task) =>
    ["queued", "starting", "running", "verifying"].includes(task.status),
  ).length;
}

export default function App() {
  const [authentication, setAuthentication] = useState<AuthenticationState>("checking");
  const [loginError, setLoginError] = useState<string | null>(null);
  const [service, setService] = useState<ServiceStatus | null>(null);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [githubStatus, setGithubStatus] = useState<GitHubStatus | null>(null);
  const [githubRepositories, setGithubRepositories] = useState<GitHubRepository[]>([]);
  const [githubLoading, setGitHubLoading] = useState(true);
  const [investigations, setInvestigations] = useState<Investigation[]>([]);
  const [repositoryAssociations, setRepositoryAssociations] = useState<RepositoryAssociation[]>([]);
  const [screen, setScreen] = useState<Screen>(screenFromLocation);
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
  const [selectedTask, setSelectedTask] = useState<Task | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);

  const navigate = useCallback((nextScreen: Screen) => {
    setScreen(nextScreen);
    if (nextScreen === "task") return;
    const route = nextScreen === "not-found" ? window.location.pathname : screenRoutes[nextScreen];
    if (window.location.pathname !== route) {
      window.history.pushState({}, "", route);
    }
  }, []);

  useEffect(() => {
    const syncRoute = () => {
      const nextScreen = screenFromLocation();
      setScreen(nextScreen);
      if (nextScreen === "task") {
        const match = window.location.pathname.match(/^\/tasks\/([^/]+)$/);
        if (match) setSelectedTaskId(decodeURIComponent(match[1]));
      }
    };
    window.addEventListener("popstate", syncRoute);
    return () => window.removeEventListener("popstate", syncRoute);
  }, []);

  useEffect(() => {
    const match = window.location.pathname.match(/^\/tasks\/([^/]+)$/);
    if (match) setSelectedTaskId(decodeURIComponent(match[1]));
  }, []);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [health, workspaceList, taskList, approvalList] = await Promise.all([
        api.health(),
        api.workspaces(),
        api.tasks(),
        api.approvals(),
      ]);
      setService(health);
      setWorkspaces(workspaceList);
      setTasks(taskList);
      setApprovals(approvalList);
      setGitHubLoading(true);
      void Promise.all([api.githubStatus(), api.githubRepositories()])
        .then(([status, repositories]) => {
          setGithubStatus(status);
          setGithubRepositories(repositories);
        })
        .catch(() => {
          setGithubStatus({
            connected: false,
            host: "github.com",
            login: null,
            reason: "GitHub status could not be loaded.",
          });
          setGithubRepositories([]);
        })
        .finally(() => setGitHubLoading(false));
      try {
        setInvestigations(await api.investigations());
      } catch {
        setInvestigations([]);
      }
      try {
        const associations = await Promise.all(
          workspaceList.map((workspace) => api.repositoryAssociations(workspace.id)),
        );
        setRepositoryAssociations(associations.flat());
      } catch {
        setRepositoryAssociations([]);
      }
      const artifactLists = await Promise.all(
        taskList.map((task) => api.artifacts(task.id)),
      );
      setArtifacts(artifactLists.flat());
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The backend request failed.");
    } finally {
      setLoading(false);
    }
  }, []);

  const checkAuthentication = useCallback(async () => {
    setAuthentication("checking");
    try {
      const session = await api.authSession();
      setAuthentication(session.authenticated ? "authenticated" : "unauthenticated");
    } catch {
      setAuthentication("offline");
    }
  }, []);

  useEffect(() => {
    void checkAuthentication();
  }, [checkAuthentication]);

  useEffect(() => {
    if (authentication === "authenticated") void refresh();
  }, [authentication, refresh, refreshKey]);

  useEffect(() => {
    if (authentication === "authenticated" && screen === "artifacts") void refresh();
  }, [authentication, refresh, screen]);

  useEffect(() => {
    const expireSession = () => {
      setAuthentication("unauthenticated");
      setLoginError("Your session expired. Sign in again.");
      setTasks([]);
      setWorkspaces([]);
      setApprovals([]);
      setArtifacts([]);
      setGithubStatus(null);
      setGithubRepositories([]);
      setSelectedTask(null);
      setSelectedTaskId(null);
    };
    window.addEventListener("devforge:unauthorized", expireSession);
    return () => window.removeEventListener("devforge:unauthorized", expireSession);
  }, []);

  useEffect(() => {
    if (!selectedTaskId) {
      setSelectedTask(null);
      return;
    }
    let active = true;
    api.task(selectedTaskId).then(
      (task) => active && setSelectedTask(task),
      (cause: unknown) =>
        active && setError(cause instanceof Error ? cause.message : "Could not load task."),
    );
    return () => {
      active = false;
    };
  }, [selectedTaskId, refreshKey]);

  useEffect(() => {
    if (authentication !== "authenticated") return;
    if (screen !== "history" && screen !== "overview") return;
    const timer = window.setInterval(() => {
      api.tasks().then(setTasks, (cause: unknown) =>
        setError(cause instanceof Error ? cause.message : "Could not refresh task history."),
      );
    }, 5000);
    return () => window.clearInterval(timer);
  }, [authentication, screen]);

  const selectedTaskStatus = selectedTask?.status;
  useEffect(() => {
    if (authentication !== "authenticated") return;
    if (!selectedTaskId || !selectedTaskStatus || !["queued", "starting", "running", "verifying"].includes(selectedTaskStatus)) {
      return;
    }
    const timer = window.setInterval(() => {
      api.task(selectedTaskId).then(setSelectedTask, (cause: unknown) =>
        setError(cause instanceof Error ? cause.message : "Could not refresh task activity."),
      );
    }, 3000);
    return () => window.clearInterval(timer);
  }, [authentication, selectedTaskId, selectedTaskStatus]);

  const activeCount = countActiveExecutions(tasks);
  const selectedWorkspace = useMemo(() => {
    if (!selectedTask) return null;
    return workspaces.find((workspace) => workspace.id === selectedTask.workspace_id) ?? null;
  }, [selectedTask, workspaces]);

  function showTask(taskId: string) {
    setSelectedTaskId(taskId);
    setScreen("task");
    window.history.pushState({}, "", `/tasks/${encodeURIComponent(taskId)}`);
  }

  function refreshData() {
    setRefreshKey((key) => key + 1);
  }

  async function createWorkspace(name: string) {
    await api.createWorkspace(name);
    refreshData();
  }

  async function createTask(workspaceId: string, prompt: string) {
    const task = await api.createTask(workspaceId, prompt);
    setSelectedTaskId(task.id);
    setSelectedTask(task);
    setScreen("task");
    window.history.pushState({}, "", `/tasks/${encodeURIComponent(task.id)}`);
    refreshData();
  }

  async function cancelTask(taskId: string) {
    await api.cancelTask(taskId, "Cancelled by user");
  }

  async function decideApproval(approvalId: number, decision: "approved" | "rejected") {
    await api.decideApproval(approvalId, decision);
    refreshData();
  }

  async function signIn(password: string): Promise<boolean> {
    setLoginError(null);
    try {
      const session = await api.login(password);
      if (!session.authenticated) throw new Error("Sign-in was not confirmed.");
      setAuthentication("authenticated");
      setRefreshKey((key) => key + 1);
      return true;
    } catch (cause) {
      setLoginError(cause instanceof Error ? cause.message : "Sign-in failed.");
      return false;
    }
  }

  async function signOut() {
    try {
      await api.logout();
      setAuthentication("unauthenticated");
      setTasks([]);
      setWorkspaces([]);
      setApprovals([]);
      setArtifacts([]);
      setSelectedTask(null);
      setSelectedTaskId(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Sign-out failed.");
    }
  }

  if (authentication === "checking") {
    return <main className="auth-page" role="status">Checking local session…</main>;
  }
  if (authentication === "offline") {
    return <OfflineState onRetry={() => void checkAuthentication()} />;
  }
  if (authentication === "unauthenticated") {
    return <LoginScreen onLogin={signIn} error={loginError} />;
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a className="brand" href="/" onClick={(event) => { event.preventDefault(); navigate("overview"); }}>
          <span className="brand-mark" aria-hidden="true">D</span>
          <span><strong>DEVFORGE</strong><small>LOCAL WORKBENCH</small></span>
        </a>
        <div className="nav-scroll">
          {["Workspace", "Build", "Review", "System"].map((group) => (
            <section className="nav-group" key={group} aria-label={group}>
              <p className="nav-label">{group}</p>
              {navigation.filter((item) => item.group === group).map((item) => (
                <button
                  className={`nav-item ${screen === item.id ? "selected" : ""}`}
                  key={item.id}
                  onClick={() => navigate(item.id)}
                  aria-current={screen === item.id ? "page" : undefined}
                >
                  <span className="nav-dot" aria-hidden="true" />{item.label}
                  {item.id === "history" && tasks.length > 0 && <span className="nav-count">{tasks.length}</span>}
                </button>
              ))}
            </section>
          ))}
        </div>
        <div className="sidebar-runtime">
          <span className={`runtime-indicator ${service?.agent.available ? "online" : "offline"}`} />
          <span><strong>{service?.agent.available ? "Agent ready" : "Agent unavailable"}</strong><small>Local runtime</small></span>
          <button className="icon-button" aria-label="Refresh backend status" onClick={refreshData}>↻</button>
        </div>
      </aside>

      <main className="main-panel">
        <header className="topbar">
          <div className="breadcrumbs"><span>DEVFORGE</span><span className="crumb-slash">/</span><strong>{screenTitle(screen)}</strong></div>
          <div className="topbar-right">
            <span className="local-badge"><span /> LOCAL ONLY</span>
            <button className="avatar" aria-label="DF Open settings" onClick={() => navigate("settings")}>DF</button>
            <button className="button button-secondary" onClick={() => void signOut()}>Sign out</button>
          </div>
        </header>

        <div className="content">
          {loading && !error ? <div className="loading-state" role="status">Connecting to local backend…</div> : null}
          {!loading && error ? <OfflineState onRetry={refreshData} /> : null}
          {!loading && !error && (
            <ScreenContent
              screen={screen}
              service={service}
              workspaces={workspaces}
              tasks={tasks}
              approvals={approvals}
              artifacts={artifacts}
              githubStatus={githubStatus}
              githubRepositories={githubRepositories}
              githubLoading={githubLoading}
              investigations={investigations}
              repositoryAssociations={repositoryAssociations}
              activeCount={activeCount}
              selectedTask={selectedTask}
              selectedWorkspace={selectedWorkspace}
              onNavigate={navigate}
              onCreateWorkspace={createWorkspace}
              onCreateTask={createTask}
              onShowTask={showTask}
              onCancelTask={cancelTask}
              onDecideApproval={decideApproval}
              onRefresh={refreshData}
            />
          )}
        </div>
      </main>
    </div>
  );
}

function screenTitle(screen: Screen) {
  if (screen === "task") return "Task detail";
  if (screen === "not-found") return "Page not found";
  return navigation.find((item) => item.id === screen)?.label ?? "Overview";
}

function OfflineState({ onRetry }: { onRetry: () => void }) {
  return (
    <section className="offline-panel">
      <span className="offline-icon" aria-hidden="true">⌁</span>
      <p className="eyebrow">LOCAL BACKEND</p>
      <h1>Backend is offline</h1>
      <p>Start the DEVFORGE API to load workspaces and task history. Nothing is simulated while the service is unreachable.</p>
      <button className="button button-primary" onClick={onRetry}>Retry connection</button>
    </section>
  );
}

function LoginScreen({
  onLogin,
  error,
}: {
  onLogin: (password: string) => Promise<boolean>;
  error: string | null;
}) {
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      if (await onLogin(password)) setPassword("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-card" aria-labelledby="login-heading">
        <p className="eyebrow">LOCAL OPERATOR</p>
        <h1 id="login-heading">Sign in to DEVFORGE</h1>
        <p>Use the local password configured for this instance. It is not stored in the browser.</p>
        <form onSubmit={(event) => void submit(event)}>
          <label htmlFor="operator-password">Password</label>
          <input
            id="operator-password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? "login-error" : undefined}
            required
            maxLength={512}
          />
          {error && <p id="login-error" className="form-error" role="alert">{error}</p>}
          <button className="button button-primary" disabled={busy || !password}>
            {busy ? "Signing in…" : "Sign in"}
          </button>
        </form>
      </section>
    </main>
  );
}

type ScreenProps = {
  screen: Screen;
  service: ServiceStatus | null;
  workspaces: Workspace[];
  tasks: Task[];
  approvals: Approval[];
  artifacts: Artifact[];
  githubStatus: GitHubStatus | null;
  githubRepositories: GitHubRepository[];
  githubLoading: boolean;
  investigations: Investigation[];
  repositoryAssociations: RepositoryAssociation[];
  activeCount: number;
  selectedTask: Task | null;
  selectedWorkspace: Workspace | null;
  onNavigate: (screen: Screen) => void;
  onCreateWorkspace: (name: string) => Promise<void>;
  onCreateTask: (workspaceId: string, prompt: string) => Promise<void>;
  onShowTask: (taskId: string) => void;
  onCancelTask: (taskId: string) => Promise<void>;
  onDecideApproval: (approvalId: number, decision: "approved" | "rejected") => Promise<void>;
  onRefresh: () => void;
};

function ScreenContent(props: ScreenProps) {
  switch (props.screen) {
    case "overview": return <Dashboard {...props} />;
    case "workspaces": return <WorkspaceScreen {...props} />;
    case "new-task": return <NewTaskScreen {...props} />;
    case "history": return <HistoryScreen {...props} />;
    case "task": return <TaskDetailScreen {...props} />;
    case "artifacts": return <ArtifactsScreen artifacts={props.artifacts} />;
    case "approvals": return <ApprovalsScreen {...props} />;
    case "github": return <GitHubScreen {...props} />;
    case "projects": return <ProjectsScreen {...props} />;
    case "investigations": return <InvestigationsScreen {...props} />;
    case "agents": return <AgentsScreen {...props} />;
    case "code-changes": return <CodeChangesScreen {...props} />;
    case "verification": return <VerificationScreen {...props} />;
    case "settings": return <SettingsScreen {...props} />;
    case "not-found": return <NotFoundScreen onNavigate={props.onNavigate} />;
  }
}

function NotFoundScreen({ onNavigate }: Pick<ScreenProps, "onNavigate">) {
  return (
    <section className="offline-panel">
      <span className="offline-icon" aria-hidden="true">404</span>
      <p className="eyebrow">UNKNOWN ROUTE</p>
      <h1>Page not found</h1>
      <p>The requested DEVFORGE page does not exist. Return to the dashboard or choose another item in navigation.</p>
      <button className="button button-primary" onClick={() => onNavigate("overview")}>Return to overview</button>
    </section>
  );
}

function Dashboard(props: ScreenProps) {
  const recent = props.tasks.slice(0, 5);
  return (
    <>
      <PageHeading eyebrow="ENGINEERING WORKSPACE" title="Build with control." description="Plan work, keep every task scoped to a local workspace, and review outcomes before they move forward.">
        <button className="button button-primary" onClick={() => props.onNavigate("new-task")}>＋ New task</button>
      </PageHeading>
      {!props.service?.agent.available && <RuntimeBanner service={props.service} />}
      <div className="metrics-grid">
        <Metric label="Workspaces" value={String(props.workspaces.length)} note="Local and isolated" />
        <Metric label="Tasks tracked" value={String(props.tasks.length)} note="Persisted in SQLite" />
        <Metric label="Active runs" value={String(props.activeCount)} note={props.activeCount ? "Currently running" : "No tasks running"} />
      </div>
      <section className="section-block">
        <div className="section-heading"><div><p className="eyebrow">RECENT ACTIVITY</p><h2>Latest tasks</h2></div><button className="text-button" onClick={() => props.onNavigate("history")}>View all →</button></div>
        {recent.length ? <TaskTable tasks={recent} workspaces={props.workspaces} onShowTask={props.onShowTask} /> : <EmptyState title="Nothing here yet" text="Create a workspace, then submit a task when the local agent runtime is ready." action="Create workspace" onClick={() => props.onNavigate("workspaces")} />}
      </section>
      <section className="section-block">
        <div className="section-heading"><div><p className="eyebrow">YOUR ENVIRONMENT</p><h2>Local workspace</h2></div><button className="text-button" onClick={() => props.onNavigate("settings")}>Runtime details →</button></div>
        <RuntimeCard service={props.service} />
      </section>
    </>
  );
}

function PageHeading({ eyebrow, title, description, children }: { eyebrow: string; title: string; description: string; children?: React.ReactNode }) {
  return <div className="page-heading"><div><p className="eyebrow">{eyebrow}</p><h1>{title}</h1><p className="page-description">{description}</p></div>{children}</div>;
}

function RuntimeBanner({ service }: { service: ServiceStatus | null }) {
  return (
    <div className="runtime-banner">
      <span className="banner-symbol" aria-hidden="true">!</span>
      <div><strong>OpenHands worker is unavailable</strong><p>{service?.agent.reason ?? "No recent healthy worker heartbeat was reported."}</p></div>
      <span className="banner-status">UNAVAILABLE</span>
    </div>
  );
}

function Metric({ label, value, note }: { label: string; value: string; note: string }) {
  return <article className="metric-card"><p>{label}</p><strong>{value}</strong><span>{note}</span></article>;
}

function WorkspaceScreen({ workspaces, onCreateWorkspace, onNavigate }: ScreenProps) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setFormError(null);
    try {
      await onCreateWorkspace(name.trim());
      setName("");
    } catch (cause) {
      setFormError(cause instanceof Error ? cause.message : "Workspace could not be created.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <PageHeading eyebrow="WORKSPACE MANAGEMENT" title="Workspaces" description="Each workspace is created under DEVFORGE's managed local data directory. Host paths are not accepted." />
      <section className="panel form-panel">
        <div><h2>Create a workspace</h2><p>Choose a clear name for the isolated project directory.</p></div>
        <form className="inline-form" onSubmit={(event) => void submit(event)}>
          <label className="sr-only" htmlFor="workspace-name">Workspace name</label>
          <input id="workspace-name" value={name} onChange={(event) => setName(event.target.value)} placeholder="e.g. Personal site" required minLength={1} maxLength={80} pattern="[A-Za-z0-9][A-Za-z0-9 _.\x2d]*" />
          <button className="button button-primary" disabled={busy || !name.trim()}>{busy ? "Creating…" : "Create workspace"}</button>
        </form>
        {formError && <p className="form-error" role="alert">{formError}</p>}
      </section>
      <section className="section-block"><div className="section-heading"><div><p className="eyebrow">MANAGED STORAGE</p><h2>Your workspaces</h2></div><span className="subtle-count">{workspaces.length} total</span></div>
        {workspaces.length ? <div className="workspace-grid">{workspaces.map((workspace) => (
          <article className="workspace-card" key={workspace.id}><div className="workspace-icon" aria-hidden="true">⌘</div><div className="workspace-info"><h3>{workspace.name}</h3><p>Created {formatDate(workspace.created_at)}</p><span>{workspace.task_count} tasks</span></div><button className="button button-secondary" onClick={() => onNavigate("new-task")}>New task</button></article>
        ))}</div> : <EmptyState title="No workspaces yet" text="Create your first managed workspace above. It will be stored locally and kept separate from arbitrary host paths." />}
      </section>
    </>
  );
}

function NewTaskScreen({ service, workspaces, onCreateTask, onNavigate }: ScreenProps) {
  const [workspaceId, setWorkspaceId] = useState(workspaces[0]?.id ?? "");
  const [prompt, setPrompt] = useState("");
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const workerReady = service?.agent.available === true;
  useEffect(() => {
    if (!workspaces.some((workspace) => workspace.id === workspaceId)) {
      setWorkspaceId(workspaces[0]?.id ?? "");
    }
  }, [workspaces, workspaceId]);
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setFormError(null);
    try {
      await onCreateTask(workspaceId, prompt.trim());
    } catch (cause) {
      setFormError(cause instanceof Error ? cause.message : "Task could not be submitted.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
    <PageHeading eyebrow="TASK SUBMISSION" title="Describe the work." description="Tasks run only through the dedicated local OpenHands worker and a managed workspace." />
      {!workspaces.length ? <EmptyState title="A workspace is required" text="Create a managed workspace before submitting a task." action="Go to workspaces" onClick={() => onNavigate("workspaces")} /> : (
        <form className="panel task-form" onSubmit={(event) => void submit(event)}>
          <label htmlFor="task-workspace">Workspace</label>
          <select id="task-workspace" value={workspaceId} onChange={(event) => setWorkspaceId(event.target.value)} required>
            {workspaces.map((workspace) => <option value={workspace.id} key={workspace.id}>{workspace.name}</option>)}
          </select>
          <label htmlFor="task-prompt">Task description</label>
          <textarea id="task-prompt" value={prompt} onChange={(event) => setPrompt(event.target.value)} rows={8} maxLength={10_000} placeholder="Describe the outcome you want. Avoid secrets and credentials." required />
          <div className="form-footer"><span>{prompt.length.toLocaleString()} / 10,000 characters · Do not include secrets</span><button className="button button-primary" disabled={busy || !prompt.trim() || !workerReady}>{busy ? "Submitting…" : "Submit task"}</button></div>
          {formError && <p className="form-error" role="alert">{formError}</p>}
          <p className="submission-note">{workerReady
            ? <><strong>Worker ready:</strong> tasks enter the persistent queue; only independently verified artifacts are available for review.</>
            : service
              ? <><strong>Worker unavailable:</strong> no task will be saved. Refresh backend status and retry when the worker is ready.</>
              : <>Checking local worker readiness…</>}</p>
        </form>
      )}
    </>
  );
}

function HistoryScreen({ tasks, workspaces, onShowTask }: ScreenProps) {
  return <><PageHeading eyebrow="TASK ACTIVITY" title="Task history" description="Review persisted task records, current states, and any activity actually reported by the backend." /><section className="section-block">{tasks.length ? <TaskTable tasks={tasks} workspaces={workspaces} onShowTask={onShowTask} /> : <EmptyState title="No tasks recorded" text="Submitted tasks will appear here with their actual backend status." />}</section></>;
}

function TaskTable({ tasks, workspaces, onShowTask }: { tasks: Task[]; workspaces: Workspace[]; onShowTask: (id: string) => void }) {
  return <div className="table-wrap"><table><thead><tr><th>Task</th><th>Workspace</th><th>Created</th><th>Status</th><th><span className="sr-only">Open details</span></th></tr></thead><tbody>
    {tasks.map((task) => <tr key={task.id}><td><button className="task-link" onClick={() => onShowTask(task.id)}>{task.prompt}</button><small className="task-id">{task.id.slice(0, 8)}</small></td><td>{workspaces.find((item) => item.id === task.workspace_id)?.name ?? "Unknown workspace"}</td><td>{formatDate(task.created_at)}</td><td><StatusPill status={task.status} /></td><td><button className="icon-button" aria-label={`Open task ${task.id.slice(0, 8)}`} onClick={() => onShowTask(task.id)}>→</button></td></tr>)}
  </tbody></table></div>;
}

function TaskDetailScreen({ selectedTask, selectedWorkspace, onNavigate, onCancelTask, onRefresh }: ScreenProps) {
  const [cancelError, setCancelError] = useState<string | null>(null);
  const [cancelBusy, setCancelBusy] = useState(false);
  const [auditEvents, setAuditEvents] = useState<AuditEvent[]>([]);
  const [auditError, setAuditError] = useState<string | null>(null);
  useEffect(() => {
    if (!selectedTask) {
      setAuditEvents([]);
      setAuditError(null);
      return;
    }
    let active = true;
    setAuditError(null);
    api.taskAudit(selectedTask.id).then(
      (events) => active && setAuditEvents(events),
      (cause: unknown) =>
        active && setAuditError(cause instanceof Error ? cause.message : "Could not load audit events."),
    );
    return () => {
      active = false;
    };
  }, [selectedTask]);
  if (!selectedTask) return <div className="loading-state" role="status">Loading task details…</div>;
  const taskId = selectedTask.id;
  const canCancel = ["blocked", "queued", "starting", "running", "verifying"].includes(selectedTask.status);
  async function cancel() {
    setCancelBusy(true);
    setCancelError(null);
    try { await onCancelTask(taskId); onRefresh(); }
    catch (cause) { setCancelError(cause instanceof Error ? cause.message : "Cancellation failed."); }
    finally { setCancelBusy(false); }
  }
  return <>
    <button className="back-link" onClick={() => onNavigate("history")}>← Back to task history</button>
    <PageHeading eyebrow="TASK DETAIL" title="Task record" description={`Workspace: ${selectedWorkspace?.name ?? "Unknown workspace"} · Created ${formatDate(selectedTask.created_at)}`}><StatusPill status={selectedTask.status} /></PageHeading>
    <div className="detail-grid"><section className="panel detail-main"><div className="section-heading"><div><p className="eyebrow">REQUEST</p><h2>Task description</h2></div></div><p className="task-prompt">{selectedTask.prompt}</p>
      {selectedTask.error && <div className="runtime-banner compact"><span className="banner-symbol" aria-hidden="true">!</span><div><strong>{taskErrorTitle(selectedTask.status)}</strong><p>{selectedTask.error}</p></div></div>}
      {canCancel && <button className="button button-secondary" disabled={cancelBusy} onClick={() => void cancel()}>{cancelBusy ? "Cancelling…" : selectedTask.status === "blocked" ? "Cancel task record" : "Cancel task"}</button>}
      {cancelError && <p className="form-error" role="alert">{cancelError}</p>}
    </section><section className="panel activity-panel"><p className="eyebrow">ACTIVITY</p><h2>Recorded events</h2>{selectedTask.events.length ? <ol className="event-list">{selectedTask.events.map((event) => <li key={event.id}><span className="event-marker" /><div><strong>{event.kind.replaceAll("_", " ")}</strong><p>{event.message}</p><time>{formatDate(event.created_at)}</time></div></li>)}</ol> : <p className="empty-copy">No events recorded.</p>}{auditError && <p className="form-error" role="alert">{auditError}</p>}{auditEvents.length > 0 && <><p className="eyebrow audit-heading">AUDIT</p><ul className="audit-list">{auditEvents.map((event) => <li key={event.id}><strong>{event.operation.replaceAll("_", " ")}</strong><span>{event.actor} · {event.result}</span><time>{formatDate(event.created_at)}</time></li>)}</ul></>}</section></div>
  </>;
}

function taskErrorTitle(status: string) {
  if (status === "blocked") return "Execution did not start";
  if (status === "timed_out") return "Task timed out";
  if (status === "cancelled") return "Task cancelled";
  return "Task failed";
}

function ApprovalsScreen({ approvals, onDecideApproval }: ScreenProps) {
  const [busyId, setBusyId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  async function decide(id: number, decision: "approved" | "rejected") {
    setBusyId(id);
    setError(null);
    try {
      await onDecideApproval(id, decision);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The decision could not be recorded.");
    } finally {
      setBusyId(null);
    }
  }
  return <>
    <PageHeading eyebrow="HUMAN REVIEW" title="Approvals" description="Record review decisions for requests that reach the review stage." />
    <div className="runtime-banner"><span className="banner-symbol" aria-hidden="true">i</span><div><strong>Decisions are records only</strong><p>Approving or rejecting a request does not execute an agent action.</p></div></div>
    {error && <p className="form-error" role="alert">{error}</p>}
    {approvals.length ? <section className="section-block"><div className="approval-list">{approvals.map((approval) => (
      <article className="panel approval-card" key={approval.id}>
        <div><p className="eyebrow">TASK {approval.task_id.slice(0, 8)}</p><h2>{approval.action.replaceAll("_", " ")}</h2><p>Requested {formatDate(approval.created_at)}</p></div>
        <StatusPill status={approval.status} />
        {approval.status === "pending" && <div className="approval-actions">
          <button className="button button-secondary" disabled={busyId === approval.id} onClick={() => void decide(approval.id, "rejected")}>Reject</button>
          <button className="button button-primary" disabled={busyId === approval.id} onClick={() => void decide(approval.id, "approved")}>{busyId === approval.id ? "Saving…" : "Approve"}</button>
        </div>}
      </article>
    ))}</div></section> : <EmptyState title="No approval requests" text="Requests will appear here only when a task reaches review. Decisions are recorded but will not trigger execution." />}
  </>;
}

function ArtifactsScreen({ artifacts }: Pick<ScreenProps, "artifacts">) {
  const [preview, setPreview] = useState<ArtifactPreview | null>(null);
  const [loadingId, setLoadingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  async function showPreview(artifact: Artifact) {
    setLoadingId(artifact.id);
    setError(null);
    setPreview(null);
    try {
      setPreview(await api.artifactPreview(artifact.id));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The artifact preview failed.");
    } finally {
      setLoadingId(null);
    }
  }
  return <>
    <PageHeading eyebrow="SAFE REVIEW" title="Artifacts" description="Only small, registered text artifacts are previewed. Content is rendered as text and is never executed." />
    {error && <p className="form-error" role="alert">{error}</p>}
    {artifacts.length ? <section className="section-block"><div className="artifact-list">{artifacts.map((artifact) => (
      <article className="panel artifact-card" key={artifact.id}>
        <div><p className="eyebrow">TASK {artifact.task_id.slice(0, 8)}</p><h2>{artifact.relative_path}</h2><p>{artifact.media_type} · {artifact.size_bytes.toLocaleString()} bytes</p></div>
        <button className="button button-secondary" disabled={loadingId === artifact.id} onClick={() => void showPreview(artifact)}>{loadingId === artifact.id ? "Loading…" : "Preview"}</button>
      </article>
    ))}</div></section> : <EmptyState title="No artifacts available" text="Artifacts appear only after a task reaches review and a safe text artifact is registered." />}
    {preview && <section className="panel artifact-preview" aria-label="Artifact preview"><div className="section-heading"><h2>{preview.relative_path}</h2><button className="button button-secondary" onClick={() => setPreview(null)}>Close preview</button></div><pre>{preview.content}</pre></section>}
  </>;
}

function RuntimeCard({ service }: { service: ServiceStatus | null }) {
  return <article className="runtime-card"><div className="runtime-card-head"><div className="runtime-avatar">OH</div><div><h3>OpenHands</h3><p>Primary coding-agent foundation</p></div><StatusPill status={service?.agent.available ? "available" : "unavailable"} /></div><div className="runtime-details"><div><span>Model</span><strong>{service?.agent.model ?? "Not reported"}</strong></div><div><span>Database</span><strong>{service?.database?.status ?? "unknown"}</strong></div><div><span>Ollama</span><strong>{service?.ollama?.status ?? "unknown"}</strong></div><div><span>Worker</span><strong>{service?.openhands?.status ?? "unknown"}</strong></div><div><span>Execution</span><strong>{service?.execution?.status ?? "unknown"}</strong></div><div><span>GitHub</span><strong>{service?.github?.status ?? "unknown"}</strong></div><div><span>Browser Use</span><strong>Deferred</strong></div></div>{service?.agent.reason && <p className="runtime-reason">{service.agent.reason}</p>}</article>;
}

function GitHubScreen({ githubStatus, githubRepositories, githubLoading }: ScreenProps) {
  const [selectedRepository, setSelectedRepository] = useState("");
  const [branches, setBranches] = useState<{ name: string; protected: boolean }[]>([]);
  const [branchError, setBranchError] = useState<string | null>(null);
  const [branchesLoading, setBranchesLoading] = useState(false);

  useEffect(() => {
    if (!selectedRepository) {
      setBranches([]);
      setBranchError(null);
      return;
    }
    const repository = githubRepositories.find((item) => item.full_name === selectedRepository);
    if (!repository) return;
    let active = true;
    setBranchesLoading(true);
    setBranchError(null);
    api.githubBranches(repository.owner, repository.name).then(
      (items) => active && setBranches(items),
      (cause: unknown) =>
        active && setBranchError(cause instanceof Error ? cause.message : "Could not load branches."),
    ).finally(() => active && setBranchesLoading(false));
    return () => { active = false; };
  }, [selectedRepository, githubRepositories]);

  return <>
    <PageHeading
      eyebrow="SOURCE CONTROL"
      title="GitHub"
      description="Read-only repository discovery through the authenticated local GitHub CLI."
    />
    <section className="panel">
      <div className="section-heading">
        <div>
          <p className="eyebrow">CONNECTION</p>
          <h2>{githubLoading ? "Checking connection" : githubStatus?.connected ? "Connected" : "Not connected"}</h2>
        </div>
        <StatusPill status={githubLoading ? "checking" : githubStatus?.connected ? "available" : "unavailable"} />
      </div>
      {githubStatus?.login && <p className="github-account">Account: <strong>{githubStatus.login}</strong> · {githubStatus.host}</p>}
      {githubStatus?.reason && <p className="runtime-reason">{githubStatus.reason}</p>}
      {!githubLoading && !githubStatus?.connected && (
        <p className="github-note">Run <code>gh auth login</code> in the same local environment as the backend, then refresh this page. Tokens are never displayed or persisted by DEVFORGE.</p>
      )}
    </section>
    <div className="runtime-banner">
      <span className="banner-symbol" aria-hidden="true">i</span>
      <div>
        <strong>Read-only integration</strong>
        <p>Repository and branch discovery are available. Remote write actions are disabled; DEVFORGE does not push, commit, or open pull requests without a separate implementation and explicit approval.</p>
      </div>
    </div>
    <section className="section-block">
      <div className="section-heading">
        <div><p className="eyebrow">AUTHORIZED REPOSITORIES</p><h2>Repositories</h2></div>
        {githubRepositories.length > 0 && <span className="subtle-count">{githubRepositories.length} total</span>}
      </div>
      {githubLoading ? (
        <p className="loading-state" role="status">Loading authorized repositories…</p>
      ) : githubRepositories.length ? (
        <div className="github-layout">
          <div className="github-list">
            {githubRepositories.map((repository) => (
              <button
                className={`github-repository ${selectedRepository === repository.full_name ? "selected" : ""}`}
                key={repository.full_name}
                onClick={() => setSelectedRepository(repository.full_name)}
              >
                <span>
                  <strong>{repository.full_name}</strong>
                  <small>{repository.private ? "Private" : "Public"} · default {repository.default_branch ?? "unknown"}</small>
                </span>
                <span aria-hidden="true">→</span>
              </button>
            ))}
          </div>
          <section className="panel github-branches">
            <p className="eyebrow">BRANCHES</p>
            {selectedRepository ? <h2>{selectedRepository}</h2> : <h2>Select a repository</h2>}
            {branchesLoading && <p className="empty-copy">Loading branches…</p>}
            {branchError && <p className="form-error" role="alert">{branchError}</p>}
            {!branchesLoading && branches.length > 0 && (
              <ul>
                {branches.map((branch) => (
                  <li key={branch.name}><span>{branch.name}</span>{branch.protected && <StatusPill status="rejected" />}</li>
                ))}
              </ul>
            )}
            {!branchesLoading && !branchError && selectedRepository && branches.length === 0 && (
              <p className="empty-copy">No branches were returned.</p>
            )}
          </section>
        </div>
      ) : <EmptyState title="No repositories available" text="Connect GitHub through the local CLI and verify repository access. DEVFORGE will only list repositories visible to the authenticated account." />}
    </section>
  </>;
}

function ProjectsScreen({ workspaces, githubRepositories, repositoryAssociations }: ScreenProps) {
  return <>
    <PageHeading eyebrow="PROJECTS & REPOSITORIES" title="Projects" description="Workspace and repository associations reported by the backend." />
    {repositoryAssociations.length ? (
      <section className="section-block">
        <div className="github-layout">
          {repositoryAssociations.map((association) => (
            <article className="panel" key={association.id}>
              <p className="eyebrow">ASSOCIATED REPOSITORY</p>
              <h2>{association.full_name}</h2>
              <p className="github-account">
                Workspace: {workspaces.find((item) => item.id === association.workspace_id)?.name ?? "Unknown"} · {association.branch}
              </p>
            </article>
          ))}
        </div>
      </section>
    ) : <EmptyState title="No repository associations" text="Repository discovery is read-only until a repository is deliberately associated with a managed workspace." />}
    {githubRepositories.length > 0 && (
      <section className="section-block">
        <div className="section-heading"><div><p className="eyebrow">GITHUB DISCOVERY</p><h2>Available repositories</h2></div><span className="subtle-count">{githubRepositories.length} total</span></div>
        <div className="github-list">{githubRepositories.slice(0, 12).map((repository) => (
          <article className="github-repository" key={repository.full_name}>
            <span><strong>{repository.full_name}</strong><small>{repository.private ? "Private" : "Public"} · default {repository.default_branch ?? "unknown"}</small></span>
          </article>
        ))}</div>
      </section>
    )}
  </>;
}

function InvestigationsScreen({ investigations, workspaces, onRefresh }: ScreenProps) {
  const [workspaceId, setWorkspaceId] = useState(workspaces[0]?.id ?? "");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.createInvestigation(workspaceId, title.trim(), description.trim());
      setTitle("");
      setDescription("");
      onRefresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not create investigation.");
    } finally {
      setBusy(false);
    }
  }

  return <>
    <PageHeading eyebrow="INVESTIGATION WORKSPACE" title="Investigations" description="Persisted operator investigations with no invented agent activity." />
    <section className="panel task-form">
      <form onSubmit={(event) => void create(event)} className="task-form">
        <label htmlFor="investigation-workspace">Workspace</label>
        <select id="investigation-workspace" value={workspaceId} onChange={(event) => setWorkspaceId(event.target.value)} required>
          {workspaces.map((workspace) => <option key={workspace.id} value={workspace.id}>{workspace.name}</option>)}
        </select>
        <label htmlFor="investigation-title">Title</label>
        <input id="investigation-title" value={title} onChange={(event) => setTitle(event.target.value)} maxLength={200} required />
        <label htmlFor="investigation-description">Description</label>
        <textarea id="investigation-description" value={description} onChange={(event) => setDescription(event.target.value)} maxLength={10_000} rows={5} required />
        <div className="form-footer"><span>Open investigations are persisted as operator records.</span><button className="button button-primary" disabled={busy || !title.trim() || !description.trim()}>Create investigation</button></div>
        {error && <p className="form-error" role="alert">{error}</p>}
      </form>
    </section>
    <section className="section-block">
      {investigations.length ? <div className="workspace-grid">{investigations.map((investigation) => (
        <article className="panel" key={investigation.id}>
          <p className="eyebrow">{investigation.status}</p>
          <h2>{investigation.title}</h2>
          <p className="page-description">{investigation.description}</p>
          <small className="task-id">Created {formatDate(investigation.created_at)}</small>
        </article>
      ))}</div> : <EmptyState title="No investigations" text="Create an investigation to persist a scoped operator record." />}
    </section>
  </>;
}

function AgentsScreen({ service }: ScreenProps) {
  return <>
    <PageHeading eyebrow="AGENT RUNTIME" title="AI Agents" description="Only the actual OpenHands runtime and worker are represented." />
    <RuntimeCard service={service} />
    <section className="panel info-panel">
      <p className="eyebrow">PLANNED ACTIVITY</p>
      <h2>Honest agent state</h2>
      <p className="page-description">No additional autonomous agents are currently registered. OpenHands remains the primary coding-agent foundation; Browser Use remains deferred.</p>
    </section>
  </>;
}

function CodeChangesScreen({ selectedTask, selectedWorkspace, onNavigate }: ScreenProps) {
  const [patches, setPatches] = useState<PatchRevision[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  useEffect(() => {
    if (!selectedTask) {
      setPatches([]);
      return;
    }
    api.patches(selectedTask.id).then(setPatches).catch((cause: unknown) =>
      setError(cause instanceof Error ? cause.message : "Could not load patches."),
    );
  }, [selectedTask]);

  async function decide(patchId: string, decision: "approved" | "rejected") {
    setBusyId(patchId);
    setError(null);
    try {
      const updated = await api.approvePatch(patchId, decision);
      setPatches((items) => items.map((item) => item.id === updated.id ? updated : item));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Approval could not be recorded.");
    } finally {
      setBusyId(null);
    }
  }

  return <>
    <PageHeading eyebrow="CODE REVIEW" title="Code Changes" description="Patch revisions are shown with their digest and approval state." />
    {!selectedTask ? (
      <EmptyState title="Select a task" text="Open a task first, then inspect its recorded patch revisions." action="Open task history" onClick={() => onNavigate("history")} />
    ) : <>
      <div className="runtime-banner">
        <span className="banner-symbol" aria-hidden="true">i</span>
        <div><strong>{selectedWorkspace?.name ?? "Selected workspace"}</strong><p>Task {selectedTask.id.slice(0, 8)} · Human approval is required before patch application.</p></div>
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
      {patches.length ? patches.map((patch) => (
        <section className="panel artifact-preview" key={patch.id}>
          <div className="section-heading"><div><p className="eyebrow">PATCH {patch.sha256.slice(0, 12)}</p><h2>{patch.applied_status}</h2></div><StatusPill status={patch.approval_status} /></div>
          <p className="github-account">Base: {patch.base_revision} · Digest: {patch.sha256}</p>
          <pre>{patch.diff_text}</pre>
          {patch.approval_status === "pending" && (
            <div className="approval-actions">
              <button className="button button-secondary" disabled={busyId === patch.id} onClick={() => void decide(patch.id, "rejected")}>Reject</button>
              <button className="button button-primary" disabled={busyId === patch.id} onClick={() => void decide(patch.id, "approved")}>Approve exact patch</button>
            </div>
          )}
          {patch.approval_status === "approved" && patch.applied_status === "not_applied" && (
            <button className="button button-primary" disabled={busyId === patch.id} onClick={async () => {
              setBusyId(patch.id);
              setError(null);
              try {
                await api.applyPatch(patch.id);
                const next = await api.patches(selectedTask.id);
                setPatches(next);
              } catch (cause) {
                setError(cause instanceof Error ? cause.message : "Patch application could not be queued.");
              } finally {
                setBusyId(null);
              }
            }}>Apply in isolated workspace</button>
          )}
        </section>
      )) : <EmptyState title="No patches recorded" text="No immutable patch revision is associated with this task." />}
    </>}
  </>;
}

function VerificationScreen({ selectedTask, onNavigate }: ScreenProps) {
  const [results, setResults] = useState<VerificationResult[]>([]);
  const [patches, setPatches] = useState<PatchRevision[]>([]);
  const [command, setCommand] = useState("");
  const [requestBusy, setRequestBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setResults([]);
    setPatches([]);
    setError(null);
    if (!selectedTask) return;
    let active = true;
    api.patches(selectedTask.id).then(async (patchList) => {
      if (!active) return;
      setPatches(patchList);
      const lists = await Promise.all(
        patchList.map((patch) => api.verifications(patch.id)),
      );
      if (active) setResults(lists.flat());
    }).catch((cause: unknown) => {
      if (active) setError(cause instanceof Error ? cause.message : "Could not load verification evidence.");
    });
    return () => { active = false; };
  }, [selectedTask]);
  return <>
    <PageHeading eyebrow="VERIFICATION" title="Verification Results" description="Execution evidence is shown only when its trusted-worker provenance can be established." />
    {!selectedTask ? <EmptyState title="Select a task" text="Open a task to inspect any recorded verification evidence." action="Open task history" onClick={() => onNavigate("history")} /> : <>
      <section className="panel">
        <p className="eyebrow">TASK {selectedTask.id.slice(0, 8)}</p>
        <h2>{selectedTask.status}</h2>
      </section>
      {patches.map((patch) => (
        <section className="panel" key={patch.id}>
          <div className="section-heading">
            <div><p className="eyebrow">PATCH</p><h2>{patch.applied_status}</h2></div>
          </div>
          <label htmlFor={`verification-command-${patch.id}`}>Verification command</label>
          <input
            id={`verification-command-${patch.id}`}
            value={command}
            onChange={(event) => setCommand(event.target.value)}
            placeholder="pytest -q tests/test_example.py"
          />
          <div className="approval-actions">
            <button
              className="button button-primary"
              disabled={requestBusy || !command.trim()}
              onClick={async () => {
                setRequestBusy(true);
                setError(null);
                try {
                  await api.requestVerification(patch.id, command.trim());
                  const lists = await Promise.all(patches.map((item) => api.verifications(item.id)));
                  setResults(lists.flat());
                } catch (cause) {
                  setError(cause instanceof Error ? cause.message : "Verification could not be queued.");
                } finally {
                  setRequestBusy(false);
                }
              }}
            >
              {requestBusy ? "Queuing…" : "Run worker verification"}
            </button>
          </div>
        </section>
      ))}
      {error && <p className="form-error" role="alert">{error}</p>}
      {!error && results.length ? <section className="section-block">{results.map((result) => (
        <article className="panel" key={result.id}>
          <div className="section-heading"><div><p className="eyebrow">{result.status}</p><h2>{result.command}</h2></div><span className="subtle-count">Exit {result.exit_code ?? "N/A"}</span></div>
          {result.output && <pre className="artifact-output">{result.output}</pre>}
        </article>
      ))}</section> : !error && <EmptyState title="No verification evidence" text="No trusted worker execution result is persisted for this task." />}
    </>}
  </>;
}

function SettingsScreen({ service }: ScreenProps) {
  return <><PageHeading eyebrow="LOCAL CONFIGURATION" title="Settings" description="Runtime and storage state reported by the local backend." /><section className="section-block"><div className="section-heading"><div><p className="eyebrow">AGENT RUNTIME</p><h2>Configured provider</h2></div></div><RuntimeCard service={service} /></section><section className="panel info-panel"><p className="eyebrow">DATA & PRIVACY</p><h2>Local-first by design</h2><ul><li>Workspace records and task metadata are stored in local SQLite.</li><li>Managed workspace folders live under the configured DEVFORGE data directory.</li><li>Browser Use remains deferred and is not installed or enabled.</li><li>Do not store secrets in task prompts or workspace artifacts.</li></ul></section></>;
}

function EmptyState({ title, text, action, onClick }: { title: string; text: string; action?: string; onClick?: () => void }) {
  return <div className="empty-state"><span className="empty-symbol" aria-hidden="true">＋</span><h3>{title}</h3><p>{text}</p>{action && onClick && <button className="button button-secondary" onClick={onClick}>{action}</button>}</div>;
}

export { Dashboard, OfflineState, RuntimeBanner, TaskTable };
