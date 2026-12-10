# Remaining Work

## P0

1. Supply an authorized backend `GITHUB_TOKEN` or `GH_TOKEN` for private repository listing and clone. Public repository metadata and clone are verified; no private credential was fabricated or assumed.
2. Supply explicit authorization and perform a Browser Use POC if Browser Use is required. The feature remains correctly deferred and is not represented as live.
3. Complete a clean-install/license/notice review before commercial release; dependency audits pass, but legal/license clearance remains release work.

## P1

1. Complete repository selection, branch, clone, and task workflow in the UI after the API clone integration is safely available.
2. Complete investigation state, timeline, cancellation, and evidence UI.
3. Add end-to-end tests for artifacts, patches, approvals, verification, and distinct runtime outage states.
4. Verify live cancellation and worker failure/recovery against the current Compose image; prior live evidence and current timeout handling are recorded separately.
5. Complete manual screen-reader testing with a native assistive-technology device or screen reader. Automated axe, keyboard, and focus checks are complete for critical/serious defects.

## Reported test-lane mismatch

The reported 3648-pass/221-fail/72-skip Bun lane could not be matched to this repository.
No Bun manifest, lockfile, lane script, or CI job exists. The direct Bun probe used the wrong runner
for Playwright and Vitest and is not evidence of DEVFORGE AI regression. The exact command and
machine/workspace that produced the reported output are required to reproduce those 221 failures.

## P2

1. Complete crash, restore, Docker-daemon, and migration recovery evidence.
2. Complete current dependency, secret, license, and notice audits.
3. Document an explicit Browser Use authorization boundary or keep it deferred.
4. Produce and verify the final agency demo sequence.
