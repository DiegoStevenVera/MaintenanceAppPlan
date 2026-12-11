# Unified PCON Calendar

PCON now exposes **Plan anual** and **Calendario**. The latter preserves the original monthly
calendar, counters, legend, selected-day activity panel, assignment dialog, date editing,
tentative-date removal, and individual day confirmation. Permissions and APIs are unchanged.

- **Mes / Semana** changes only the calendar board. Both modes share subsystem, category and
  location filters, selected day, legend, day panel and actions. Clearing filters is explicit;
  switching modes or periods does not clear them. Filter values include the current selection
  even if that value has no matches in the newly loaded period.
- Month navigation advances by month. Week navigation advances by seven days, preserving the
  selected weekday. **Hoy** selects today and the corresponding week/month. Switching mode centers
  on the selected date. Weeks run Monday–Sunday in America/Lima, including December/January.
- Weekly loading retrieves and deduplicates all monthly plan pages needed by the seven visible
  days. It renders proposed, confirmed and executed plan items instead of relying exclusively on
  draft week proposals. Switching view is read-only and does not create a planning session.
- Weekly counters show dated jobs in that week and undated pending jobs in the selected day's
  month. Monthly counters continue to summarize the whole month. Both respect shared filters.
- Selecting a day header or event updates the same day panel. Edits, assignment, removal and
  confirmation refresh the currently selected mode. Assignment still offers only **Solo mes**
  activities for the selected day's month, constrained by the shared filters. The dialog retains
  its own search and filters.
- The 24-hour grid has bounded inner scrolling. Narrow layouts place the day panel below it.
  Overlapping jobs use separate lanes; jobs crossing midnight are clipped into each visible day.
  Missing/nonpositive durations retain a small estimated visual block without changing records.
  Event labels have fixed visual bounds anchored at their start time; short blocks show fewer
  text lines instead of expanding above 00:00 or into another hour. Full details remain in the
  day panel and accessibility value.
- Independent weekly toolbar, pending panel, hierarchy/summary UI and its bulk-confirmation control
  are removed. Weekly history remains available in the shared history sheet; no data is deleted.
- Calendar requests carry an identity so older responses cannot replace a newer period.

## Checks

```sh
xcrun swiftc frontend/ios/MaintenanceAppMock/Models/PCONCalendarSupport.swift frontend/ios/Tests/PCONCalendarRegression.swift -o /tmp/maintenance-pcon-calendar-regression
/tmp/maintenance-pcon-calendar-regression
```

The regression uses the production date/layout helper and checks Monday/Sunday limits, cross-year
weeks, both monthly query periods, overnight clipping, exact midnight exclusion, late-day bounds
and overlapping lanes. Build the `MaintenanceApp` scheme for iOS Simulator. Interactive checks
require a logged-in account and reachable DEV/QA API; do not create or confirm real maintenance
activities simply to inspect the interface.
