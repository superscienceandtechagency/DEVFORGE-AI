export type AgentStatus = {
  available: boolean;
  provider: string;
  model: string;
  reason: string | null;
};

export type ServiceStatus = {
  status: string;
  agent: AgentStatus;
  browser_use: string;
};

export type AuthStatus = { authenticated: boolean };

export type Workspace = {
  id: string;
  name: string;
  created_at: string;
  task_count: number;
};

export type TaskEvent = {
  id: number;
  kind: string;
  message: string;
  metadata: Record<string, string>;
  created_at: string;
};

export type Approval = {
  id: number;
  task_id: string;
  action: "file_write" | "command_execution" | "network_access" | "external_side_effect";
  status: "pending" | "approved" | "rejected";
  created_at: string;
  decided_at: string | null;
  decided_by: string | null;
};

export type Artifact = {
  id: string;
  task_id: string;
  workspace_id: string;
  relative_path: string;
  media_type: string;
  size_bytes: number;
  sha256: string;
  created_at: string;
};

export type ArtifactPreview = Artifact & { content: string };

export type AuditEvent = {
  id: number;
  task_id: string;
  operation: string;
  actor: string;
  result: string;
  created_at: string;
};

export type GitHubStatus = {
  connected: boolean;
  host: string;
  login: string | null;
  reason: string | null;
};

export type GitHubRepository = {
  full_name: string;
  name: string;
  owner: string;
  private: boolean;
  default_branch: string | null;
  url: string;
  updated_at: string;
};

export type GitHubBranch = {
  name: string;
  protected: boolean;
};

export type Task = {
  id: string;
  workspace_id: string;
  prompt: string;
  status: string;
  outcome: string | null;
  error: string | null;
  created_at: string;
  updated_at: string;
  events: TaskEvent[];
};

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...init?.headers },
    });
  } catch (error) {
    if (error instanceof TypeError) {
      throw new Error("The DEVFORGE backend is offline. Start the API and try again.", {
        cause: error,
      });
    }
    throw error;
  }
  if (!response.ok) {
    if (response.status === 401 && !path.startsWith("/auth/")) {
      window.dispatchEvent(new Event("devforge:unauthorized"));
    }
    const body = (await response.json().catch(() => null)) as
      | { detail?: string | { msg?: string }[] }
      | null;
    const detail = body?.detail;
    const message = Array.isArray(detail)
      ? detail.map((item) => item.msg).filter(Boolean).join("; ")
      : detail;
    throw new Error(typeof message === "string" ? message : `Request failed (${response.status}).`);
  }
  return (await response.json()) as T;
}

export const api = {
  authSession: () => request<AuthStatus>("/auth/session"),
  login: (password: string) =>
    request<AuthStatus>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ password }),
    }),
  logout: () => request<AuthStatus>("/auth/logout", { method: "POST" }),
  health: () => request<ServiceStatus>("/health"),
  workspaces: () => request<Workspace[]>("/workspaces"),
  createWorkspace: (name: string) =>
    request<Workspace>("/workspaces", { method: "POST", body: JSON.stringify({ name }) }),
  tasks: () => request<Task[]>("/tasks"),
  task: (id: string) => request<Task>(`/tasks/${encodeURIComponent(id)}`),
  createTask: (workspace_id: string, prompt: string) =>
    request<Task>("/tasks", {
      method: "POST",
      body: JSON.stringify({ workspace_id, prompt }),
    }),
  cancelTask: (id: string, reason: string) =>
    request<Task>(`/tasks/${encodeURIComponent(id)}/cancel`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  approvals: () => request<Approval[]>("/approvals"),
  decideApproval: (id: number, decision: "approved" | "rejected") =>
    request<Approval>(`/approvals/${id}/decision`, {
      method: "POST",
      body: JSON.stringify({ decision }),
    }),
  artifacts: (taskId: string) =>
    request<Artifact[]>(`/tasks/${encodeURIComponent(taskId)}/artifacts`),
  artifactPreview: (id: string) =>
    request<ArtifactPreview>(`/artifacts/${encodeURIComponent(id)}/preview`),
  taskAudit: (taskId: string) =>
    request<AuditEvent[]>(`/tasks/${encodeURIComponent(taskId)}/audit`),
  githubStatus: () => request<GitHubStatus>("/github/status"),
  githubRepositories: () => request<GitHubRepository[]>("/github/repositories"),
  githubBranches: (owner: string, repo: string) =>
    request<GitHubBranch[]>(
      `/github/repositories/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/branches`,
    ),
};
