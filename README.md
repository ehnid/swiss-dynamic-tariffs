# Swiss Dynamic Tariffs

<p align="center">
  <img src="https://raw.githubusercontent.com/ehnid/swiss-dynamic-tariffs/main/custom_components/swiss_dynamic_tariffs/brand/icon.png" alt="Swiss Dynamic Tariffs logo" width="220">
</p>

[![GitHub release](https://img.shields.io/github/v/release/ehnid/swiss-dynamic-tariffs)](https://github.com/ehnid/swiss-dynamic-tariffs/releases)
[![Tests](https://github.com/ehnid/swiss-dynamic-tariffs/actions/workflows/tests.yaml/badge.svg)](https://github.com/ehnid/swiss-dynamic-tariffs/actions/workflows/tests.yaml)
[![HACS](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://hacs.xyz)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Swiss Dynamic Tariffs brings time-varying prices from supported Swiss energy
providers into Home Assistant. It creates translated sensors and a
user-managed, interactive tariff dashboard without requiring YAML or an
additional chart card.

## Motivation

The project was started by an electrical engineer as a practical way to
experiment with home automation and to support the shift towards dynamic
electricity prices in Switzerland. Making tariff signals visible and usable in
Home Assistant should help households move flexible consumption away from peak
periods.

The initiator's engineering conviction is that widespread, tariff-driven load
shifting can avoid or defer a substantial share of grid reinforcement,
particularly on Swiss distribution grid levels 5 and 7. This is the motivation
behind the project rather than a quantified promise: the actual effect depends
on adoption, local grid constraints, simultaneous behaviour and network
planning.

## Features

- Multiple tariff options from the same provider can be configured separately.
- Current, next, minimum, maximum and average price sensors are created for
  every available price component.
- A forecast sensor exposes the original periods, including multi-hour bands.
- The user-managed dashboard combines the complete provider-published window
  with Recorder values that are no longer available from the provider.
- Day buttons cover every available forecast date, including data beyond
  24 hours.
- The compact chart includes labelled axes, values on hover and an expandable
  tariff table.
- Sensor and dashboard text is available in German, English, French and Italian.

## Supported tariffs

These names are shown in the Home Assistant configuration flow:

| Flow option                                                      | Price components                          |
| ---------------------------------------------------------------- | ----------------------------------------- |
| BKW – dynamische Einspeisevergütung                              | Feed-in                                   |
| CKW – Home Dynamic                                               | Electricity, grid usage, grid, integrated |
| CKW – Business Dynamic                                           | Electricity, grid usage, grid, integrated |
| Groupe E – Vario                                                 | Grid, integrated                          |
| Primeo Energie – Netz dynamisch                                  | Electricity, grid usage, grid, integrated |
| Primeo Energie – Netz dynamisch (AVAG)                           | Electricity, grid usage, grid, integrated |
| Primeo Energie – Netz dynamisch (ELAG)                           | Electricity, grid usage, grid, integrated |
| EKZ – Energie Dynamisch + Netz 400D                              | Integrated                                |
| EKZ Einsiedeln – Energie Dynamisch + Netz 400D                   | Integrated                                |
| Elektra Aettenschwil – Einheitstarif mit dynamischer Netznutzung | InnoStrom, contract-dependent             |
| AEW – Classic Dynamic                                            | InnoStrom, contract-dependent             |
| AEW – Power Dynamic                                              | InnoStrom, contract-dependent             |
| Energie Thun – Netznutzung Haushalt dynamisch                    | InnoStrom, contract-dependent             |
| EW Höfe – Höfner Stromnetz 400B Vario                            | InnoStrom, contract-dependent             |
| IBB Brugg – BasisDynamisch                                       | InnoStrom, contract-dependent             |
| AIL – Casa & PMI dinamica Tìacqua                                | Electricity, grid usage, integrated       |

For [InnoStrom v2](https://portal.dynamische-stromtarife.ch/docs/apiv2), enter
your metering code and customer token without the Bearer prefix. The server
selects the actual contract by meter. The selected name labels the device.
Each meter can be added once. Home Assistant prompts for a replacement token
if access is rejected. These profiles require a utility that issues personal
InnoStrom credentials. The API schema was tested with fixtures only.

[AIL](https://www.ail.ch/privati/elettricita/prodotti/Tariffa-dinamica/tariffa-dinamica.html)
uses its public Italian daily table. The published total includes Tìacqua
and taxes, excluding VAT. The night band runs from 22:00 on the displayed
date to 06:00 the following day. The dashboard splits it at midnight for
display only. A changed table format can interrupt updates.

No tariff is preselected. The user must explicitly choose the required
provider/tariff combination.

The amount and horizon of data are controlled by each provider. The integration
shows all periods returned by the provider and does not invent missing prices.

## Installation

### HACS

[![Open your Home Assistant instance and add this repository to HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=ehnid&repository=swiss-dynamic-tariffs&category=integration)

1. Add this repository to HACS as an integration.
2. Install **Swiss Dynamic Tariffs**.
3. Restart Home Assistant.
4. Open **Settings → Devices & services → Add integration**.
5. Search for **Swiss Dynamic Tariffs** and select a tariff.

Tagged releases contain the `swiss_dynamic_tariffs.zip` package expected by
HACS.

### Manual installation

1. Copy `custom_components/swiss_dynamic_tariffs` into the
   `custom_components` directory of your Home Assistant configuration.
2. Restart Home Assistant.
3. Add **Swiss Dynamic Tariffs** under **Settings → Devices & services**.

## Sensors

For every price component supported by a tariff, the integration creates:

| Sensor                | Meaning                                                                 |
| --------------------- | ----------------------------------------------------------------------- |
| Current               | Price of the active period.                                             |
| Next                  | Price of the next published period.                                     |
| Cheapest period       | Lowest price among periods that have not ended.                         |
| Most expensive period | Highest price among periods that have not ended.                        |
| Average               | Average weighted by the full elapsed duration of each unexpired period. |

One additional **Tariff forecast** sensor contains the complete period window
currently published by the provider. This includes earlier periods of the
current day when the provider still returns them:

- its state is the total published duration in hours;
- `prices` contains the original tariff periods;
- each period contains ISO 8601 `start` and `end` timestamps;
- `available_from`, `available_until` and `period_count` summarize the range;
- prices use CHF/kWh.

The forecast also reports `source_url`, `tariff_name`, `fetched_at`,
`published_at` (when supplied), `components`, distinct durations in
`period_minutes`, `retained_until` for BKW and `vat_included` (null when unknown).
The binary sensor and `tomorrow_available` indicate continuous period coverage
of tomorrow in Switzerland. Individual components may have gaps.

### Cheapest continuous window

Call `swiss_dynamic_tariffs.cheapest_window` using your forecast sensor.
Choose a component from the table below and a duration in whole minutes.
Optional `earliest_start` and `latest_start` bound the **start** time and
require ISO 8601 timestamps with an offset. The search starts no earlier
than now. For example, in an automation action sequence:

```yaml
- action: swiss_dynamic_tariffs.cheapest_window
  data:
    entity_id: sensor.example_forecast
    component: integrated
    duration_minutes: 120
  response_variable: plan
```

`plan.window` contains UTC `start` and `end`, `average_price`, `unit` and
`component`. Check for null before using it. A gap or insufficient coverage
can leave no valid window. Equal prices favour the earliest start. The
action only calculates a plan and never switches devices.

### Price components

| API term      | Meaning                                                      |
| ------------- | ------------------------------------------------------------ |
| `electricity` | Energy-only price for electricity consumed from the grid.    |
| `feed_in`     | Compensation for electricity exported to the grid.           |
| `grid_usage`  | Dynamic network usage charge without the energy price.       |
| `grid`        | Network charge including provider-reported grid levies.      |
| `integrated`  | Provider-specific combined price, normally energy plus grid. |

Fixed charges, taxes and VAT depend on the provider response and may not be
included. Home Assistant translates display names. Integration unique IDs stay
stable, while users may rename entity IDs normally.

## Dashboard

During setup, choose whether to create a shared **Swiss Dynamic Tariffs**
dashboard and show it in the sidebar. This option is on by default. Turning
it off leaves any existing dashboard unchanged. A new dashboard appears
under **Settings → Dashboards**, where users can change its title, icon,
visibility and order or delete it. Its stored layout uses a regular bundled
card rather than depending on Lovelace strategy registration, and it contains
one tariff frame for every configured forecast.

Without a dashboard, open **Settings → Devices & services → Swiss Dynamic
Tariffs → Entities** and select a current price sensor for its recorded
history. Under **Developer tools → States**, inspect the **Tariff forecast**
sensor's `prices` attribute for published intervals and prices.

With the checkbox enabled, setup creates or shows the dashboard before
the first price request. Entries that opted in on v0.6.3 repeat this step
once on upgrade, even if the dashboard was hidden or deleted. Subsequent
restarts respect deletions and sidebar changes. The time axis uses three-hour
labels on wide charts and six-hour labels on compact charts in the Home
Assistant time zone.
An unchanged strategy-only dashboard created by version 0.5.6 is migrated to
the regular bundled panel card automatically during the next restart. A legacy
provisioning marker also repairs a missing old dashboard once. User-edited
dashboard content is never replaced.

To create or restore the dashboard at any time, open **Settings → Devices &
services → Swiss Dynamic Tariffs → Configure**, choose **Create or restore
dashboard**, and confirm. The same action is available on every configured
tariff entry. It also shows a hidden dashboard in the sidebar without changing
its layout. Manual creation with the **Swiss Dynamic Tariffs** Community
strategy remains available under **Settings → Dashboards → Add dashboard**.

Each card provides:

- a responsive tariff frame whose desktop maximum is 40% of the current screen
  width and which uses the full available width on phones;
- a chart that scales with its tariff frame instead of using a fixed size;
- today's recorded prices up to the current period;
- all currently published future periods;
- one-click navigation through every available forecast day;
- minimum, maximum and current/next values;
- a current-time marker, Y-axis labels with two decimal places and exact values
  on hover;
- one shared Y-axis range across all visible tariff graphs, with a zero-based
  scale unless negative prices require additional space;
- 10-rappen grid intervals from zero and a highlighted zero line;
- an expandable table that remains open during data refreshes.

Today is selected initially. The selection remains unchanged during updates. If
there are no values for the selected day, the card reports this instead of
silently switching dates.

### Historical values

The provider-published window is the first source for today's past values. This
directly preserves complete Primeo Energie, AVAG and ELAG days while their API
continues to return them. If a provider has already removed an earlier period,
the card reads Home Assistant's history for the matching **Current price**
sensors and combines those records with the published window by exact start/end
timestamp. Provider values take precedence where both sources cover a period.

States recorded by releases before 0.5.0 do not contain exact tariff-period
attributes. The dashboard reconstructs those older values from their Recorder
timestamps on a quarter-hour grid; newer exact period boundaries take
precedence wherever available.

This requires Home Assistant Recorder/History to record those sensors. Without
history data, the card still displays every period currently supplied by the
provider.

From version 0.5.3, the current-price sensors advance after every scheduled
15-minute refresh even if the provider returns an unchanged list or two
consecutive periods have the same price. This gives Recorder one state with
exact boundaries per quarter-hour. A gap can be recovered while the provider
still publishes that period; after it disappears from the source, Recorder is
the only historical source.

### Adding the card elsewhere

Add a card by entity and choose a **Tariff forecast** sensor. On supported Home
Assistant versions, the card picker suggests **Swiss Dynamic Tariffs – Tariff
forecast** automatically. The **Swiss Dynamic Tariffs** Community dashboard
strategy is also available under **Settings → Dashboards → Add dashboard**.

## Data behaviour and limitations

- Updates run every 15 minutes.
- Provider timestamps are retained with their timezone information.
- BKW may switch its endpoint to the newly published day. The integration keeps
  already fetched, not-yet-ended periods so the active price does not vanish.
- A provider may publish only tomorrow's values or temporarily return no data.
- Historical chart values are limited by the user's Recorder retention and
  exclusion settings.

## Troubleshooting

### A dashboard update is not visible

Update the integration in HACS and restart Home Assistant. The dashboard's
responsive overview card uses a release-specific component name and frontend
cache key. A manually added card may additionally require a browser refresh or
a reload of the Home Assistant Companion app because browsers cannot replace an
already registered custom element in a running page.

### No past values are shown

Check that Recorder/History is enabled and that the corresponding **Current
price** sensors are not excluded. History can only be displayed after Home
Assistant has recorded sensor states.

### No later day button is shown

The integration creates one button per date actually published by the provider.
If only today and tomorrow are returned, no additional date can be displayed.

## Development documentation

- [Contributing](CONTRIBUTING.md)
- [Architecture](docs/architecture.md)
- [Architecture decision: dashboard time series](docs/adr/0001-dashboard-time-series.md)
- [Architecture decision: user-managed dashboard](docs/adr/0002-user-managed-dashboard.md)
- [Architecture decision: published periods and planning](docs/adr/0003-published-periods.md)

## License

Swiss Dynamic Tariffs is distributed under the [MIT License](LICENSE).
