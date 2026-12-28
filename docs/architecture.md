# Architecture

This document describes the stable structure and data contracts of Swiss
Dynamic Tariffs. Design choices and their alternatives are recorded separately
under [`docs/adr`](adr/).

## Project intent

The integration exists to make Swiss dynamic tariffs usable for practical home
automation and load-shifting experiments. Its motivating engineering thesis is
that sufficiently broad, price-responsive consumption can lower coincident
peaks and avoid or defer substantial reinforcement of distribution grid levels
5 and 7.

The software cannot measure or guarantee that system-level outcome. Adoption,
local bottlenecks, simultaneous customer behaviour and the network operator's
planning criteria remain outside the integration. The technical design
therefore concentrates on a narrower contribution: exposing provider data
faithfully, transparently and in a form that Home Assistant automations can
use.

## Responsibilities

The integration has three boundaries:

1. **Providers** translate external EVU APIs into a common tariff model.
2. **Home Assistant entities** expose current, derived and forecast values.
3. **The frontend** presents recorded and forecast values without changing the
   tariff data.

Keeping these boundaries separate allows a provider to be added without
rewriting the coordinator, sensors or dashboard.

```mermaid
flowchart LR
    EVU["EVU API"] --> Provider["TariffProvider"]
    Provider --> Model["TariffPeriod list"]
    Model --> Coordinator["DataUpdateCoordinator"]
    Coordinator --> Sensors["Price sensors"]
    Coordinator --> Forecast["Forecast sensor"]
    Sensors --> Recorder["Home Assistant Recorder"]
    Recorder --> Card["Tariff dashboard card"]
    Forecast --> Card
```

## Backend data flow

### Provider layer

`providers/base.py` defines the `TariffProvider` contract. Implementations:

- perform asynchronous network requests;
- parse provider-specific payloads;
- return timezone-aware `TariffPeriod` objects;
- populate only price components supplied by the provider;
- express prices in CHF/kWh.

`providers/registry.py` is the single source of truth for configuration-flow
options. A tariff variant gets its own `TariffOption`, even when it shares a
provider implementation with other variants.

### Common model

`models.py` defines `TariffPeriod`. Each period has an exact `start`, `end` and
optional values for:

- `electricity`;
- `feed_in`;
- `grid_usage`;
- `grid`;
- `integrated`.

Missing components remain `None`. They are never inferred from unrelated
values.

### Coordinator

`coordinator.py` refreshes provider data every 15 minutes and supplies all
entities from one cached response.

New publications replace the previous snapshot. Only BKW enables retention,
and only when its first returned period starts at the next Swiss midnight.
Unexpired periods ending by that boundary survive the switch in memory.
Recorder remains responsible for historical retention.

Minimum, maximum and average use periods that have not ended. The average
weights their full durations in UTC seconds. The coordinator checks tomorrow
for continuous coverage between consecutive Zurich midnights. A binary sensor
and the forecast attribute expose the result. The forecast carries provenance
and publication metadata separately from the individual prices.

InnoStrom uses validated meter credentials. AIL reads the dated public table,
including the previous overnight band. The response-only action in `window.py`
reads the coordinator associated with the selected forecast. It minimizes the
time-weighted price for a fixed duration within the supplied start bounds.
See [ADR 0003](adr/0003-published-periods.md).

## Entity contracts

`sensor.py` creates five sensors for every component supported by the provider:

- current;
- next;
- minimum;
- maximum;
- average.

Unique IDs contain the config-entry ID, component and sensor role. Existing
unique IDs are a compatibility contract and must not be renamed.

Price sensor attributes include:

| Attribute          | Purpose                                                     |
| ------------------ | ----------------------------------------------------------- |
| `start`, `end`     | Exact period represented by the state, when applicable.     |
| `tariff_component` | Component represented by the entity.                        |
| `tariff_role`      | Current, next, minimum, maximum or average role.            |
| `tariff_entry_id`  | Stable link between entities belonging to one tariff entry. |

The forecast sensor exposes the complete period window currently returned by
the provider under `prices`, including past periods that remain published. Its
state is the sum of the published durations in hours. `tariff_entry_id` links it
to the corresponding current-price sensors without depending on user-editable
entity IDs or names.

The linking attributes are intentionally data, not presentation: the frontend
can discover renamed entities while provider and entity code remain unaware of
dashboard layout.

## Dashboard ownership

The setup form stores the sidebar dashboard choice per tariff. Before fetching
prices, entries with an explicit opt-in restore the dashboard and sidebar
visibility once. A successful request sets `dashboard_ready` on that entry.
This includes opted-in v0.6.3 entries. Subsequent loads and legacy entries
without a preference respect the deletion marker. Setup and manual repair
share a lock while provisioning the same dashboard. Opting out does not remove
an existing dashboard or exclude a tariff from the shared view.

`dashboard.py` provisions one Lovelace storage dashboard through Home
Assistant's active `DashboardsCollection`. Because the same collection backs
the dashboard settings UI, the created item behaves like a user-created
dashboard: title, icon, sidebar visibility and ordering can be changed, and the
dashboard can be deleted.

A small integration-owned storage marker records successful initial
provisioning. If a current-layout marker exists but the dashboard does not,
deletion is treated as intentional and the dashboard is not recreated. A
missing dashboard with a legacy marker is recreated once during layout
migration; this repairs installations where users removed the strategy-based
dashboard after it failed to load. Existing matching dashboards are adopted
without changing their layout. Explicit setup and repair can enable sidebar
visibility. The chart uses three- or six-hour ticks aligned to local clock
hours in the Home Assistant time zone, including on daylight saving transitions.
The dashboard configuration contains a normal panel view with the stable
`custom:swiss-dynamic-tariffs-panel` card; tariff entities remain dynamically
discovered at render time.

The config-entry options flow exposes an explicit dashboard repair action. It
calls the same provisioning function with permission to ignore a current
deletion marker, but the existing-dashboard guard remains in force. The action
can therefore restore a missing dashboard without overwriting user content.
It completes with empty option data because it performs an immediate action;
this also avoids relying on version-dependent config-entry injection into
Home Assistant's `OptionsFlow`.

Releases through 0.5.6 stored only the
`custom:swiss-dynamic-tariffs` strategy. A layout version in the provisioning
marker migrates that exact integration-created configuration to the stable
card. Any other configuration is treated as user-edited and is not changed.

Home Assistant currently exposes storage-dashboard creation through its
WebSocket collection but not as a public Python helper. The integration obtains
the already-loaded collection from the registered list command. It must not
open a second collection on the same storage file, because that would bypass
the live listeners responsible for immediate UI updates and later deletion.

See
[ADR 0002: User-managed dashboard lifecycle](adr/0002-user-managed-dashboard.md)
for the ownership and deletion rationale.

## Frontend data flow

The bundled JavaScript registers:

- a custom tariff card;
- a responsive overview card used by the dashboard strategy;
- a dashboard strategy;
- card-picker metadata.

For each card:

1. All provider-published periods are parsed from the forecast sensor.
2. Current-price sensors belonging to the same `tariff_entry_id` are found.
3. Home Assistant History is queried for the current day.
4. Historical states with recorded `start`/`end` attributes retain those exact
   boundaries.
5. Older states without period attributes are expanded from their Recorder
   timestamps onto the quarter-hour grid. This preserves history written before
   the linkage attributes were introduced in version 0.5.0.
6. Exact history and provider periods are merged by start/end timestamp.
7. The result is clipped to the selected calendar day in the configured
   Home Assistant timezone, including bands spanning midnight.

The later data source wins during a merge. Provider data is applied after
history, making the latest payload authoritative if both sources cover the same
period.

History loading is cached by date, entity ID and current period start. This
avoids a Recorder query for every Home Assistant state refresh while ensuring a
new query occurs when the active quarter-hour changes.

Although a provider may return the same full tariff list throughout the day,
the coordinator notifies its sensor listeners after every scheduled 15-minute
refresh. The current-price sensor is time-dependent: its value and exact
`start`/`end` attributes must advance to the active period even when the fetched
list compares equal. Recorder can therefore retain every quarter-hour,
including consecutive periods with identical prices.

History is optional. If the endpoint is unavailable or Recorder excludes the
current-price sensors, the card continues with the complete period window still
published by the provider.

See
[ADR 0001: Dashboard time-series composition](adr/0001-dashboard-time-series.md)
for the rationale and alternatives.

## Time and forecast horizon

All comparisons use absolute timestamps. Calendar grouping and labels use
Home Assistant's configured timezone.

Today and tomorrow are always available as navigation choices. Additional
buttons are created for every further date present in the provider data; there
is no hard-coded 24-hour forecast limit.

The automatically provisioned dashboard stores a stable responsive overview
card directly in a panel-layout view. The optional Community strategy generates
the same layout for manually created dashboards. The overview caps each
complete tariff card—not just its SVG—at 40% of
`window.screen.width` on desktop. The limit therefore follows the user's screen,
not the width of the Home Assistant content frame. On the 1920 × 1080 reference
screen this is 768 pixels. If the browser window is narrowed, that same maximum
occupies a progressively larger proportion of the window. Cards wrap when
several tariffs are configured. At viewport widths of 800 pixels or less, every
card uses the full available panel width.

The SVG has no fixed CSS width or height. Its logical view box is recalculated
from the measured card width, and its height follows a bounded aspect ratio.
This keeps text and touch targets legible on phones without letting a desktop
chart dominate the page. `ResizeObserver` follows orientation and layout
changes; older WebViews receive a one-time post-attachment measurement instead.
Y-axis tick labels use exactly two decimal places; tooltips and table cells
retain the provider precision.

### Shared price scale

Every visible tariff card reports the raw minimum and maximum of all price
components currently plotted in that card. The responsive overview aggregates
those extrema and sends one common Y-axis range back to every card. Selecting a
different date or loading additional Recorder history recalculates the common
range. A standalone manually added tariff card applies the same rounding rules
to its own data.

The common upper bound is the next CHF 0.10 step at or above the global maximum.
The lower bound is zero while all values are non-negative. If any value is
negative, the lower bound is rounded down to the next CHF 0.05 step. Horizontal
grid lines remain anchored to zero at CHF 0.10 intervals, even when the lower
boundary lies on an intermediate five-rappen step. The zero grid line is solid
and visually stronger than the other grid lines.

This makes price levels directly comparable between tariffs without hiding
negative compensation or adding arbitrary percentage padding around each
individual series.

## Frontend state preservation

The card is re-rendered when Home Assistant state changes. User interaction is
stored on the card instance:

- selected day;
- expanded/collapsed table state.

These values are read before replacing the shadow DOM and applied to the new
markup, preventing automatic updates from resetting the interface.

## Error handling

- Provider failures become `UpdateFailed` and preserve coordinator semantics.
- Initial provider failures raise `ConfigEntryNotReady`.
- A missing History response affects only past chart values.
- Missing values for a selected day produce an explicit empty state.
- Unsupported price components are omitted rather than displayed as zero.

## Frontend delivery and caching

The JavaScript file is served through Home Assistant's static-path support. The
query-string cache key is read from `manifest.json`, so every integration
version loads a matching frontend bundle.

The strategy's responsive overview and its internal card also use component
names derived from that version. The automatically stored dashboard references
a separate stable overview tag, preventing Lovelace strategy-registration
timing from blocking the complete dashboard. Browsers cannot redefine an
existing custom element, so versioning the internal elements prevents a Home
Assistant reconnect from silently retaining the previous graph implementation.
Stable public tags may require a page reload after an upgrade.

The public card, stable overview and versioned internal elements must use
distinct JavaScript constructors. The Custom Elements registry rejects
registering one constructor under two names; violating this rule aborts module
evaluation and leaves a fresh panel blank. Dedicated subclasses therefore share
behaviour without sharing constructor identity.

The manifest version, JavaScript `FRONTEND_VERSION` and panel component name
must be changed together for each published frontend change. A regression test
enforces this contract and emulates the browser's constructor-uniqueness rule.

## Validation

The required local checks are:

```bash
pre-commit run --all-files
pytest --cov=custom_components.swiss_dynamic_tariffs
node --check custom_components/swiss_dynamic_tariffs/frontend/swiss-dynamic-tariffs.js
```

GitHub Actions additionally runs HACS and Hassfest validation. A `v*` tag
triggers the release workflow, which verifies the tag/version match and builds
the HACS ZIP.
