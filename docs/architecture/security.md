# Security architecture

**Status:** Partial local-only controls implemented; not a security review or release approval.

## Assets and threats

Assets include client source, credentials, browser state, task history, artifacts, and deployment secrets. Threats include malicious repository instructions, prompt injection in pages, workspace path escape, host/network access, secret leakage, unsafe external actions, dependency compromise, unauthorized access, and resource exhaustion.

## Required controls

- Workspace folders are generated beneath managed storage. Artifact access uses workspace-relative POSIX paths and descriptor-based no-follow opens; traversal and symlink tests pass. The API requires a configured single local operator password and uses expiring random session cookies stored only as SHA-256 digests in SQLite. Five invalid logins trigger a 15-minute in-process lockout; this is not multi-user authorization or a remotely deployable identity system.
- Mount only selected workspace directories; never mount the entire home directory. Use disposable least-privilege execution and bounded CPU, memory, disk, and time.
- Keep policy outside model-controlled content. Treat source files, page text, downloads, and tool output as untrusted.
- Keep browser and coding runtimes, profiles, credentials, and permissions separate.
- Enforce browser targets at navigation and network-egress layers; validate redirects and private/local address access.
- Approval/rejection records are available only for tasks in review and are audited. Decisions do not dispatch or authorize an agent action in the current build.
- Application code does not log request bodies; cancellation free-text is not persisted. The local operator password is loaded only from `DEVFORGE_AUTH_PASSWORD` and is not stored in the database; opaque session-token digests are stored there. Prompts are stored in SQLite and artifact content may contain secrets; comprehensive secret detection/redaction is not implemented. No upstream provider credentials are configured by the current application.
- Bind local-only services to loopback. Mutating API requests require an exact configured `Origin`; the session cookie is HttpOnly and SameSite=Strict. The local HTTP mode does not set Secure, so do not expose services remotely or outside loopback. HTTPS termination, secure-cookie configuration, stronger operational rate limiting, and a deployment security review are still required before remote access.
- Pin dependencies and runtime images; scan and review notices before distribution.
- Task transition guards and a terminal timeout record exist, but there is no run scheduler, runtime-stop confirmation, or process/session cleanup implementation.

These recommendations do not imply that containers, allowlists, or approvals eliminate risk. Remote deployment, client data, production credentials, and legal compliance need separate review.
