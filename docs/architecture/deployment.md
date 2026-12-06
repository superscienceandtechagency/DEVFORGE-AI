# Deployment

**Status:** Local WSL development startup is implemented and smoke-tested; container deployment and release operations remain incomplete.

## Local development target

Windows with WSL 2/Linux, with repository and disposable projects stored in the Linux filesystem where practical. Run the UI and DEVFORGE API locally. Run OpenHands using its current officially supported method with loopback-only ports and narrow workspace mounts. Add Docker only after Docker Desktop WSL integration is available and verified.

The current environment is Ubuntu 24.04 under WSL 2. The Linux `docker` CLI is unavailable, but Docker Desktop 29.9.2 is reachable through the Windows `docker.exe` CLI and WSL Docker socket. WSL and Docker-container access to Windows Ollama are verified. OpenHands v1.60.1 SDK dependencies and a matching Agent Server image are verified in the isolated spike, and the bounded disposable task passed OH-001 acceptance. The application adapter and task execution remain disabled pending OH-002. `scripts/dev.sh` starts the API/UI on loopback and was tested with isolated data and alternate ports. Browser Use remains deferred.

## Configuration and operations

Set the required `DEVFORGE_AUTH_PASSWORD` through the local environment (32+ random characters); never commit it. The API uses a single local operator session. Keep settings, databases, and artifacts in application-owned directories with restrictive permissions. Database maintenance is available through `python -m devforge_api.maintenance`: online backup and validation, integrity checks, restore to a new file, and dry-run-by-default retention pruning. See [database recovery](./database.md#database-maintenance). These commands do not include workspace contents and do not provide encrypted/off-host backup. The OpenHands spike example uses the local Ollama endpoint and an immutable Agent Server image digest; it is not product deployment configuration.

Do not use privileged containers or mount the Docker socket for agent convenience. Expose services only on loopback by default. Verify the effective bind address and workspace mounts as part of setup.

## Deployment stages

1. **Local spike:** disposable workspace, documented OpenHands setup, manual inspection, no public exposure.
2. **Private team pilot:** only after authentication/authorization, per-user access checks, secrets controls, backups, monitoring, and restore are verified.
3. **Client/multi-tenant hosting:** deferred pending isolation architecture, threat model, operational readiness, and separate approval.
