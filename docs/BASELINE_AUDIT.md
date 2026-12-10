# Baseline Audit

**Audited:** 2026-12-07

## Repository baseline

- Branch: `main`
- Latest baseline commit: `6e721ca`
- Existing implementation changes remain uncommitted.
- Stack: FastAPI, React/TypeScript/Vite, SQLite, Docker Compose, OpenHands, Ollama, Playwright.
- Backend entrypoint: `devforge_api.main:app`.
- Development API port: configurable, default `8000`.
- Development Vite port: configurable, default `5173`.

## Startup defect corrected

The development launcher previously treated an unavailable OpenHands worker as a prerequisite for API and Vite startup. This caused the frontend to remain unreachable even when the API and dashboard were healthy.

The launcher now:

- Starts the API and waits for `/api/v1/health`.
- Starts Vite independently.
- Starts the worker only when the configured OpenHands Python environment exists.
- Keeps task submission gated by truthful worker readiness.
- Performs no destructive process cleanup.

## Live frontend acceptance

The API and Vite were started on explicit loopback ports `18020` and `15183`. API health returned `status=ok` with `agent.available=false`. Playwright authenticated with the test operator and captured desktop, tablet, and mobile dashboard screenshots under `artifacts/ui/`. No captured viewport had horizontal overflow or console errors.

## Phase 1 and 2 implementation audit

- Navigation was state-only and did not preserve browser routes. It now uses real `/`-based paths and a protected not-found state.
- The dashboard metric cards no longer pad single-digit values with leading zeroes.
- The development launcher now waits for API and Vite independently of worker health and attempts a graphical browser opener.
- Vite and API can remain running while OpenHands is unavailable.
- All existing sidebar pages are reachable and render real backend-backed or honest unavailable states.

## External blockers

- Ollama was not reachable at `127.0.0.1:11434`.
- The OpenHands worker therefore did not report a fresh healthy heartbeat.
- No fresh AI task or live GitHub repository operation was claimed.
