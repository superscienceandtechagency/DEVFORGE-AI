# Browser automation

**Status:** Proposed; disabled until an authorized-target proof of concept passes.

## Upstream findings

The Browser Use Python repository documents both local browser control and hosted services. The latest release endpoint at research time reported **0.13.14**, commit `2cc71890e65056b67fdb29d98bb407749c15bb08`. Its package metadata requires Python 3.11 or later and pins several dependencies. In particular, its `anyio==4.12.1` pin conflicts with the OpenHands SDK workspace's current `anyio>=4.14.2` constraint. Keep the two runtimes isolated unless a future pinned compatibility test proves otherwise.

The open-source package and hosted Browser Use APIs are different products and APIs. Do not assume Cloud features, pricing, or behavior apply to a local install.

## Proof of concept and integration

Run the local library in a separate disposable environment against a local or explicitly authorized demo site. Record browser/runtime versions and verify launch, navigation, interaction, screenshots/evidence, error reporting, cancellation, and clean session termination. Browser automation remains opt-in.

Enforce destination policy outside model judgment at navigation and network-egress boundaries; validate redirects, subresources, downloads, and DNS/private-address behavior. A model instruction or URL allowlist alone is not a network security boundary. Isolate browser profiles and do not import personal cookies or accounts.

Require review/approval before messages, purchases, account changes, publishing, deletion, payment, or other consequential operations. Page text, screenshots, downloads, and tool output are untrusted instructions/data. Do not store credentials in task logs or browser artifacts. Keep hosted Browser Use disabled unless the user separately approves cost and data handling.
