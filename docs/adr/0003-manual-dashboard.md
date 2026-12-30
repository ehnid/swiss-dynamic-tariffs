# ADR 0003: Let users add the Community dashboard

## Context

Earlier releases used a private WebSocket handler to access Lovelace storage.
Startup could recreate deleted dashboards or unhide an unrelated dashboard
with the same title. A checkbox could not make that private API stable.

## Decision

Supersede [ADR 0002](0002-user-managed-dashboard.md). Explain manual creation
in the setup form and README. Keep the strategy, card and static module.
Remove both automatic provisioning and the repair action.

## Consequences

Home Assistant owns dashboard creation and sidebar settings. Users add the
dashboard themselves. Existing dashboard layouts continue using the stable
card registration. Old preferences and storage markers remain untouched.
