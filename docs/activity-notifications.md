# Daily Activity Notifications

## User Flow

Open **Notificar actividades** from Inicio or Preventivos, or **Notificar actividad** from a
completed preventive's detail. Select the operational date and day/night shift. The detail entry
preselects that activity and uses its actual end date when available.

The source includes completed/closed preventive activities with a finalized preventive report.
Only the latest finalized version of the latest report contributes data; companion calibration
reports and drafts do not duplicate the activity. Day runs 08:00–20:00, night 20:00–08:00 next day,
using America/Lima. Assignment uses completion time, with the closing boundary inclusive: an
activity ending exactly at 20:00 belongs to day, one ending exactly at 08:00 to the previous night.

Select activities and review OT, title, location, actual dates/times, participants, description,
and final status. Missing information must be completed. These edits affect only the notification,
not reports or master data. The description initially uses completed report steps, falling back
to the report summary. No missing OT codes, participants or operational outcomes are invented.

Two templates preserve the supplied fixed wording:

- **Conformidad:** lists OT/activity pairs and compacts compatible OT prefixes in the subject.
  Requires acknowledgement that the equipment may be operated and that there are no complementary
  comments, plus an operative final status for every selected activity.
- **Resumen del turno:** includes an actual HTML table with all eight requested columns. Requires
  acknowledgement that the files have already been uploaded to SAP. This feature does not upload
  files or check SAP. Cross-midnight times also show their date.

Choose **Vista previa**, review the rendered message, then **Enviar correo** to open native Mail.
Both templates use the same activity selection; choose and prepare each separately. The initial
recipient is always the authenticated user's email, never a recipient supplied by the client.
Native Mail still permits the user to edit a draft before sending, as in existing report mail.

## Technical Boundaries

- `GET /api/v1/activity-notifications/activities?day=YYYY-MM-DD&shift=DAY|NIGHT` loads sources.
- `POST /api/v1/activity-notifications/preview` rechecks activity status and report version IDs,
  validates times/data, escapes dynamic HTML, and returns recipient, subject, HTML/plain body,
  warnings and send readiness. It does not send or persist email.
- Uses existing preventive module permissions: READ for the source endpoint, WRITE for preparation
  and the UI entry. No new role grant or schema migration.
- Changing selection, values, date, shift, template, confirmations or session invalidates preview.
  Late responses cannot replace a newer selection or another user's recipient.
- No automatic timer, SMTP server, external AI, SAP integration, attachment upload, PDF attachment,
  or notification-delivery history is introduced. The example's `Image` placeholders are not
  treated as attachments.
- MessageUI shares the existing report composer, with an optional HTML flag that defaults to false
  for existing PDF emails. A configured Mail account is required on the iPad. Simulators generally
  cannot send mail. Mail's sent callback means accepted for sending, not confirmed delivery.

## Verification

The notification editor resolves field bindings by activity ID on every read/write, rather than
retaining array-index bindings from `ForEach($rows)`. During reload/removal, an outgoing control
can still read its snapshot, but late edits cannot recreate a removed activity or affect a
different row. Successful loads are retained across view-task restarts; request IDs discard
superseded responses. This fixes the confirmed Xcode crash in the generated row getter
(`Swift/ContiguousArrayBuffer.swift: Index out of range`).

Run the binding regression on macOS using the production model:

```sh
xcrun swiftc frontend/ios/MaintenanceAppMock/Models/ActivityNotificationRow.swift frontend/ios/Tests/NotificationRowBindingRegression.swift -o /tmp/maintenance-notification-binding-regression
/tmp/maintenance-notification-binding-regression
```

It checks normal edits, reordering, removed/replaced rows, late control callbacks, current-data
reads after reload, and 1000 repeated clear/reload cycles.

- `tests/test_activity_notification_templates.py`: fixed text, grouped/mixed OTs, HTML escaping,
  eight table columns, confirmations, inoperative outcomes, duplicate rows, field completeness,
  aware times, shift boundaries, night dates and recipient/header injection rejection.
- `tests/integration/test_activity_notifications.py`: PostgreSQL sources, finalized-version
  selection, calibration/draft exclusion, participant lookup, own-email recipient, permission
  checks, reopened activity rejection and unchanged report data. Run only with
  `TEST_NOTIFICATIONS_DB=1` against a disposable migrated PostgreSQL database.
- Build the `MaintenanceApp` scheme for iOS Simulator. Physical-iPad Mail configuration and actual
  delivery remain a manual check; automated tests never send email.
