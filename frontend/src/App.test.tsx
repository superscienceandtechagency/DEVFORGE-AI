import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";

const health = {
  status: "ok",
  agent: {
    available: false,
    provider: "OpenHands",
    model: "qwen2.5-coder:7b",
    reason: "No recent healthy OpenHands worker heartbeat was reported.",
  },
  browser_use: "deferred",
};

function response(data: unknown, ok = true) {
  return Promise.resolve({
    ok,
    status: ok ? 200 : 503,
    json: () => Promise.resolve(data),
  } as Response);
}

describe("DEVFORGE application", () => {
  afterEach(() => {
    cleanup();
  });

  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const path = String(input);
        if (path.endsWith("/auth/session")) return response({ authenticated: true });
        if (path.endsWith("/health")) return response(health);
        if (path.endsWith("/workspaces")) return response([]);
        if (path.endsWith("/approvals")) return response([]);
        if (path.endsWith("/tasks")) return response([]);
        return response({ detail: "Not found" }, false);
      }),
    );
  });

  it("renders real backend status and does not imply the agent is ready", async () => {
    render(<App />);
    expect(await screen.findByText("OpenHands worker is unavailable")).toBeInTheDocument();
    expect(screen.getAllByText("unavailable").length).toBeGreaterThan(0);
    expect(screen.getAllByText(/No recent healthy OpenHands worker heartbeat/).length).toBeGreaterThan(0);
  });

  it("shows a clear offline state when the API cannot be reached", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("fetch failed")));
    render(<App />);
    expect(await screen.findByText("Backend is offline")).toBeInTheDocument();
    expect(screen.getByText(/Nothing is simulated/)).toBeInTheDocument();
  });

  it("requires a local operator login before loading the application", async () => {
    let authenticated = false;
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const path = String(input);
      if (path.endsWith("/auth/session")) return response({ authenticated });
      if (path.endsWith("/auth/login")) {
        authenticated = true;
        return response({ authenticated: true });
      }
      if (path.endsWith("/auth/logout")) {
        authenticated = false;
        return response({ authenticated: false });
      }
      if (path.endsWith("/health")) return response(health);
      if (path.endsWith("/workspaces")) return response([]);
      if (path.endsWith("/tasks")) return response([]);
      if (path.endsWith("/approvals")) return response([]);
      return response({ detail: "Not found" }, false);
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Sign in to DEVFORGE" })).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalledWith(
      "/api/v1/workspaces",
      expect.anything(),
    );
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "local test password" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("OpenHands worker is unavailable")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/auth/login",
      expect.objectContaining({ method: "POST", credentials: "same-origin" }),
    );
    fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: "Sign in to DEVFORGE" })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/auth/logout",
      expect.objectContaining({ method: "POST", credentials: "same-origin" }),
    );
  });

  it("does not submit a task when the dedicated worker is unavailable", async () => {
    const workspace = {
      id: "workspace-1",
      name: "Test workspace",
      created_at: "2026-01-01T00:00:00Z",
      task_count: 0,
    };
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const path = String(input);
      if (path.endsWith("/auth/session")) return response({ authenticated: true });
      if (path.endsWith("/health")) return response(health);
      if (path.endsWith("/workspaces")) return response([workspace]);
      if (path.endsWith("/approvals")) return response([]);
      if (path.endsWith("/tasks")) return response([]);
      return response({ detail: "Not found" }, false);
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "New task" }));
    fireEvent.change(await screen.findByLabelText("Task description"), {
      target: { value: "Write an example" },
    });
    expect(screen.getByText(/Worker unavailable/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Submit task" })).toBeDisabled();
    expect(fetchMock).not.toHaveBeenCalledWith(
      "/api/v1/tasks",
      expect.objectContaining({ method: "POST" }),
    );
  });

  it("submits a task to the persistent queue when the backend reports a ready worker", async () => {
    const workspace = {
      id: "workspace-1",
      name: "Test workspace",
      created_at: "2026-01-01T00:00:00Z",
      task_count: 0,
    };
    const readyHealth = {
      ...health,
      agent: { ...health.agent, available: true, reason: null },
    };
    const task = {
      id: "task-1",
      workspace_id: workspace.id,
      prompt: "Write an example",
      status: "queued",
      outcome: null,
      error: null,
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
      events: [{ id: 1, kind: "task_queued", message: "Task queued for the local OpenHands worker", metadata: { status: "queued" }, created_at: "2026-01-01T00:00:00Z" }],
    };
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input);
      if (path.endsWith("/auth/session")) return response({ authenticated: true });
      if (path.endsWith("/health")) return response(readyHealth);
      if (path.endsWith("/workspaces")) return response([workspace]);
      if (path.endsWith("/approvals")) return response([]);
      if (path.endsWith("/tasks") && init?.method === "POST") return response(task);
      if (path.endsWith("/tasks/task-1")) return response(task);
      if (path.endsWith("/audit")) return response([]);
      if (path.endsWith("/tasks")) return response([]);
      return response({ detail: "Not found" }, false);
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "New task" }));
    fireEvent.change(await screen.findByLabelText("Task description"), {
      target: { value: "Write an example" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Submit task" }));
    expect(await screen.findByRole("heading", { name: "Task record" })).toBeInTheDocument();
    expect(await screen.findByText("Task queued for the local OpenHands worker")).toBeInTheDocument();
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/v1/tasks",
        expect.objectContaining({ method: "POST" }),
      );
    });
  });

  it("records approval decisions through the API and explains they do not execute actions", async () => {
    const approval = {
      id: 7,
      task_id: "task-12345678",
      action: "file_write" as const,
      status: "pending" as const,
      created_at: "2026-01-01T00:00:00Z",
      decided_at: null,
      decided_by: null,
    };
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input);
      if (path.endsWith("/auth/session")) return response({ authenticated: true });
      if (path.endsWith("/health")) return response(health);
      if (path.endsWith("/workspaces")) return response([]);
      if (path.endsWith("/tasks")) return response([]);
      if (path.endsWith("/approvals/7/decision")) {
        expect(JSON.parse(String(init?.body))).toEqual({ decision: "approved" });
        return response({ ...approval, status: "approved", decided_by: "local-user" });
      }
      if (path.endsWith("/approvals")) return response([approval]);
      return response({ detail: "Not found" }, false);
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    expect(await screen.findByText("OpenHands worker is unavailable")).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Approvals" })[0]);
    expect(await screen.findByRole("heading", { name: "file write" })).toBeInTheDocument();
    expect(screen.getByText(/does not execute an agent action/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/v1/approvals/7/decision",
        expect.objectContaining({ method: "POST" }),
      );
    });
  });

  it("previews registered artifact content as text through the API", async () => {
    const task = {
      id: "task-12345678",
      workspace_id: "workspace-1",
      prompt: "Review result",
      status: "review",
      outcome: null,
      error: null,
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
      events: [],
    };
    const artifact = {
      id: "artifact-1",
      task_id: task.id,
      workspace_id: task.workspace_id,
      relative_path: "src/demo.txt",
      media_type: "text/plain",
      size_bytes: 12,
      sha256: "digest",
      created_at: "2026-01-01T00:00:00Z",
    };
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const path = String(input);
      if (path.endsWith("/auth/session")) return response({ authenticated: true });
      if (path.endsWith("/health")) return response(health);
      if (path.endsWith("/workspaces")) return response([]);
      if (path.endsWith("/tasks")) return response([task]);
      if (path.endsWith(`/tasks/${task.id}/artifacts`)) return response([artifact]);
      if (path.endsWith(`/artifacts/${artifact.id}/preview`)) {
        return response({ ...artifact, content: "<not executable>" });
      }
      if (path.endsWith("/approvals")) return response([]);
      return response({ detail: "Not found" }, false);
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    expect(await screen.findByText("OpenHands worker is unavailable")).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Artifacts" })[0]);
    fireEvent.click(await screen.findByRole("button", { name: "Preview" }));
    expect(await screen.findByText("<not executable>")).toBeInTheDocument();
    expect(screen.getByText("<not executable>").tagName).toBe("PRE");
  });

  it("shows honest read-only GitHub connection status", async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const path = String(input);
      if (path.endsWith("/auth/session")) return response({ authenticated: true });
      if (path.endsWith("/health")) return response(health);
      if (path.endsWith("/workspaces")) return response([]);
      if (path.endsWith("/tasks")) return response([]);
      if (path.endsWith("/approvals")) return response([]);
      if (path.endsWith("/github/status")) return response({
        connected: true,
        host: "github.com",
        login: "agency-user",
        reason: null,
      });
      if (path.endsWith("/github/repositories")) return response([{
        full_name: "agency-user/devforge",
        name: "devforge",
        owner: "agency-user",
        private: false,
        default_branch: "main",
        url: "https://github.com/agency-user/devforge",
        updated_at: "2026-01-01T00:00:00Z",
      }]);
      return response({ detail: "Not found" }, false);
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    expect(await screen.findByText("OpenHands worker is unavailable")).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "GitHub" })[0]);
    expect(await screen.findByRole("heading", { name: "GitHub" })).toBeInTheDocument();
    expect(await screen.findByText("Connected")).toBeInTheDocument();
    expect(screen.getByText("agency-user/devforge")).toBeInTheDocument();
    expect(screen.getByText(/Remote write actions are disabled/)).toBeInTheDocument();
  });

  it("refreshes task artifacts when opening the artifact review screen", async () => {
    const workspace = {
      id: "workspace-1",
      name: "Test workspace",
      created_at: "2026-01-01T00:00:00Z",
      task_count: 0,
    };
    const queuedTask = {
      id: "task-1",
      workspace_id: workspace.id,
      prompt: "Create a verified artifact",
      status: "queued",
      outcome: null,
      error: null,
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
      events: [],
    };
    const reviewedTask = { ...queuedTask, status: "review" };
    const artifact = {
      id: "artifact-1",
      task_id: queuedTask.id,
      workspace_id: workspace.id,
      relative_path: "frontend_live_acceptance.txt",
      media_type: "text/plain",
      size_bytes: 64,
      sha256: "digest",
      created_at: "2026-01-01T00:00:00Z",
    };
    const readyHealth = {
      ...health,
      agent: { ...health.agent, available: true, reason: null },
    };
    let taskListFetches = 0;
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input);
      if (path.endsWith("/auth/session")) return response({ authenticated: true });
      if (path.endsWith("/health")) return response(readyHealth);
      if (path.endsWith("/workspaces")) return response([workspace]);
      if (path.endsWith("/approvals")) return response([]);
      if (path.endsWith("/tasks") && init?.method === "POST") return response(queuedTask);
      if (path.endsWith(`/tasks/${queuedTask.id}/artifacts`)) {
        return response(taskListFetches >= 3 ? [artifact] : []);
      }
      if (path.endsWith(`/tasks/${queuedTask.id}`)) return response(reviewedTask);
      if (path.endsWith("/tasks")) {
        taskListFetches += 1;
        if (taskListFetches === 1) return response([]);
        return response(taskListFetches >= 3 ? [reviewedTask] : [queuedTask]);
      }
      return response({ detail: "Not found" }, false);
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "New task" }));
    fireEvent.change(await screen.findByLabelText("Task description"), {
      target: { value: queuedTask.prompt },
    });
    fireEvent.click(screen.getByRole("button", { name: "Submit task" }));
    expect(await screen.findByRole("heading", { name: "Task record" })).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Artifacts" })[0]);
    expect(await screen.findByRole("heading", { name: artifact.relative_path })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith(
      `/api/v1/tasks/${queuedTask.id}/artifacts`,
      expect.anything(),
    );
  });
});
