# Architecture

**Status:** Architecture direction approved; local API/UI lifecycle, approval/audit, and safe text-preview foundations are implemented. Agent execution and several security/review controls remain incomplete.
**Scope:** Local-first agency developer workbench; client-facing multi-tenancy is out of MVP scope.

## Principles

- OpenHands remains the primary coding-agent foundation.
- Prefer OpenHands Agent Server's documented REST/WebSocket interface behind a thin DEVFORGE adapter. First prove the upstream workflow independently; do not fork or reimplement its agent runtime.
- Browser Use is optional and isolated from the coding runtime until a separate proof of concept passes.
- Enforce workspace, network, approval, and resource policies outside model-controlled prompts.
- Start with one local application and one metadata store; add services only for a demonstrated need.
- Treat repository contents, web pages, downloads, prompts, and tool output as untrusted.
- A terminated run is not necessarily a successful run. Preserve explicit verification outcomes.

## Proposed documents

| Document | Scope |
|---|---|
| [System overview](./system-overview.md) | Components, flows, and trust boundaries |
| [Frontend](./frontend.md) | Proposed UI stack and workflows |
| [Backend](./backend.md) | API, policy, task orchestration, and storage boundaries |
| [Agent system](./agent-system.md) | OpenHands evaluation and integration |
| [Browser automation](./browser-automation.md) | Browser Use proof of concept and policy |
| [Database](./database.md) | MVP persistence and future migration |
| [Security](./security.md) | Threats and controls |
| [Deployment](./deployment.md) | WSL 2, Docker, and deployment stages |
| [Decisions](./decisions/) | Proposed ADRs awaiting approval |

These documents record the architecture direction approved by the user on 2026-11-01, based on the six draft requirements documents. Approval is not evidence of full product implementation, OpenHands compatibility, or legal clearance. The diagrams remain target architecture; compare them with the current slice before production deployment.
