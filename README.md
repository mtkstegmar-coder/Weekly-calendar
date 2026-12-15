# Weekly Skedda calendar

Every Monday ~06:00 (Budapest) a GitHub Action pulls the week's bookings from the
Skedda / AllBooked API (read-only) and publishes a viewable HTML calendar
(same design as `Heti_naptár_…html`: one column per day, colour per space group,
hover/click for details, click a day header to widen it).

```
generate_calendar.py            fetch -> map -> render
send_email.py                   e-mails the current + next week files (optional)
template.html                   the calendar page (data is injected at build time)
.github/workflows/weekly-calendar.yml   Monday schedule + publish
tests/mock_skedda.py            offline fake API for testing
```

## Set-up (about 10 minutes)

1. **API key**: Skedda -> Integrations -> Developer -> Create key. Choose the expiry
   (note the date - the job fails once the key expires). Copy it; it is shown once.
2. **GitHub**: create a repository and upload these files.
3. Repo -> Settings -> Secrets and variables -> Actions -> New repository secret:
   name `SKEDDA_API_KEY`, value = the key.
4. Repo -> Settings -> Pages -> Source: **GitHub Actions**.
5. Actions tab -> "Weekly Skedda calendar" -> **Run workflow**. When it finishes, the
   link appears in the run summary (and under Settings -> Pages). Bookmark it.

After that it runs by itself every Monday. Each run also keeps the week's HTML file
as a downloadable artifact (90 days).

> **Privacy:** GitHub Pages sites are public to anyone with the link. The page shows
> booking titles, times, spaces and the custom field - no holder names or e-mails.
> If that is not acceptable, remove the three Pages steps from the workflow and
> download the file from the run's artifacts instead (or ask for an e-mail step).

## Run it on your own computer first (recommended)

```bash
export SKEDDA_API_KEY="your-key"        # Windows PowerShell: $env:SKEDDA_API_KEY="your-key"
WEEK_START=2026-11-09 python3 generate_calendar.py
# open site/index.html
```

Test without the real API: `python3 tests/mock_skedda.py some_calendar.html 8765`, then
`SKEDDA_API_BASE=http://127.0.0.1:8765 SKEDDA_API_KEY=test-key python3 generate_calendar.py`.

## Settings (environment variables / workflow `env:`)

| Variable | Default | Meaning |
|---|---|---|
| `SKEDDA_API_KEY` | - | required |
| `VENUE_TZ` | `Europe/Budapest` | zone used to cut Monday 00:00 - Sunday 23:59 |
| `WEEK_START` | current week's Monday | any Monday, `YYYY-MM-DD` |
| `WEEK_OFFSET` | `0` | `1` = next week instead (if you prefer a Sunday-night run) |
| `CUSTOM_FIELD_PREFIX` | `Melyik aj` | start of the booking custom field's label shown in the tooltip |
| `EXCLUDE_TYPES` | none | e.g. `unavailable` to hide blocked-out slots (types: internal, user, unavailable, event, service) |

## Behaviour notes

- Cron is UTC-only, so the workflow triggers at 04:07 and 05:07 UTC and a gate step lets
  through only the run that lands in the 06:xx hour in Budapest (summer/winter handled).
  GitHub can delay scheduled runs by several minutes, so expect ~06:10 rather than 06:00.
- Recurring bookings appear as individual occurrences; cancelled occurrences and deleted
  bookings are simply absent.
- A booking running past midnight is cut at 23:59 in its start day's column.
- Within a booking, the main space is listed before changing rooms (the colour group is
  taken from the first space).
- Beta API: if Skedda changes it, the error text from the API is printed in the run log.

## Added in v2

- **Custom field always visible** inside each booking block (bold, after the time), not only on hover.
- **Next week** is generated too: `index.html` = current week, `kovetkezo-het.html` = next week.
- **E-mail** (optional): add these repository secrets and both weeks are attached every Monday:
  `SMTP_HOST`, `SMTP_PORT` (587 or 465), `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM`, `MAIL_TO`
  (several recipients separated by commas). Without `SMTP_HOST` the step does nothing.
  Gmail needs an app password (2-step verification on); Microsoft 365 often has SMTP AUTH
  disabled - ask your IT admin for the SMTP details.
- **Wall displays / MagicINFO**: add the page URL as URL content; set `AUTO_REFRESH_SECONDS`
  (e.g. 900) in the workflow so a screen that stays on the page reloads itself.
