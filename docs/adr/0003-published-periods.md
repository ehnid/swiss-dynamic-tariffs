# ADR 0003 — Preserve variable-duration publications and plan continuous loads

- Status: Accepted
- Date: 2026-12-28

## Context

BKW replaces today's publication before the evening ends. Other sources
can correct or withdraw periods. InnoStrom selects a contract per meter.
AIL publishes four unequal bands with a night row crossing midnight.

## Decision

Validate timezone, positive elapsed duration, price presence, finite values
and non-overlap. Keep gaps and partial components. Replace each snapshot,
except for unexpired BKW periods before an explicit next-midnight switch.
The forecast distinguishes the latest publication and fetch timestamps
from the end of any retained prefix. Missing VAT information stays unknown.
The original sensor identifiers and units remain stable.

Use one configuration entry per InnoStrom meter. The local tariff name
labels the selection. The v2 API resolves the actual contract. Keep the
token in entry data and send it only in the authorization header. Map grid
work to grid usage and DSO work to grid including levies. Exclude demand
and fixed fees. See the [API schema](https://portal.dynamische-stromtarife.ch/api/v2/swagger_doc.json).

Interpret the [AIL night row](https://www.ail.ch/privati/elettricita/prodotti/Tariffa-dinamica/tariffa-dinamica.html)
as starting on the table date. Verify the selected date, units, columns and
times. Display overnight bands on both calendar days without changing
provider boundaries. Exact Recorder samples stop legacy reconstruction.

Calculate durations in UTC and calendar coverage in Zurich. Use full
unexpired periods for the mean. The planning action can take fractions
of periods and requires uninterrupted coverage of the requested component.

## Alternatives and consequences

Keeping all old rows could mask withdrawals. Expanding long bands into
quarter-hours would invent period boundaries. Averaging by row count
would give unequal durations equal weight. Keeping native boundaries
requires date clipping in the dashboard and duration weighting in the
backend. AIL layout changes can cause explicit failures. BKW retention
does not survive a restart. InnoStrom cannot verify a display label from
the returned prices. Planning ignores fixed charges and assumes constant
power during the run.
