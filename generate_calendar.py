#!/usr/bin/env python3
"""
Weekly Skedda / AllBooked calendar generator.

Pulls every booking occurrence for one Monday-Sunday week from the Skedda API
(read-only) and renders them into a self-contained, viewable HTML calendar
(template.html), one column per day, colour-coded by space group.

Only the Python standard library is used (Python 3.9+).

Environment variables
---------------------
SKEDDA_API_KEY      (required) API key from Integrations -> Developer
SKEDDA_API_BASE     API base URL, default https://api.skedda.com
VENUE_TZ            IANA zone used to cut the week, default Europe/Budapest
WEEK_START          Monday of the week to export (YYYY-MM-DD). Default: the
                    Monday of the current week, i.e. when the job runs on
                    Monday 06:00 it exports Monday..Sunday of that same week.
                    Use WEEK_OFFSET=1 for "next week" instead.
WEEK_OFFSET         Whole weeks to shift the default week (default 0)
                    The page always contains TWO weeks: the chosen week and the next one.
CUSTOM_FIELD_PREFIX Name (start of the label, case-insensitive) of the booking
                    custom field shown in the tooltip. Default "Melyik aj".
EXCLUDE_TYPES       Comma-separated booking types to leave out, from
                    internal,user,unavailable,event,service. Default: none.
FACILITY_A_NAME     Button label for the spaces matched by SPACES_PREFIX/SPACES_INCLUDE
                    (default "Multicsarnok").
FACILITY_B_NAME     Button label for all the OTHER spaces (default "Edzőcsarnok").
                    Bookings that touch both groups appear in both.
SPACES_PREFIX       Only show spaces whose name starts with this text (case-insensitive),
                    e.g. "Multi " . Several prefixes: separate with ";".
SPACES_INCLUDE      Only show these spaces, exact names, one per line or separated by ";"
                    (case, spaces and "/ " spacing are ignored). Can be combined with
                    SPACES_PREFIX (a space is kept if it matches either). If neither is
                    set, all spaces are shown.
OUTPUT_DIR          Where to write files, default ./site
OUTPUT_NAME         File name of the "main" output, default index.html. A copy
                    named Heti_naptar_<monday>.html is always written as well.
AUTO_REFRESH_SECONDS  If set (e.g. 900), the page reloads itself that often -
                    useful for wall displays / digital signage. Default: off.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
API_BASE = os.environ.get("SKEDDA_API_BASE", "https://api.skedda.com").rstrip("/")
PAGE_SIZE = int(os.environ.get("SKEDDA_PAGE_SIZE", "100"))  # API max is 100

HU_MONTHS = ["jan.", "febr.", "márc.", "ápr.", "máj.", "jún.",
             "júl.", "aug.", "szept.", "okt.", "nov.", "dec."]


# --------------------------------------------------------------------------- #
# API access
# --------------------------------------------------------------------------- #
class SkeddaError(RuntimeError):
    pass


def api_get(path: str, params: list[tuple[str, str]], api_key: str, retries: int = 5) -> tuple[dict, dict]:
    """GET one page. Returns (json_body, response_headers). Handles 429/5xx retries."""
    url = f"{API_BASE}/api/v1/{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)  # encodes '+' in offsets as %2B
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
        "User-Agent": "skedda-weekly-calendar/1.0",
    })
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.load(resp), dict(resp.headers)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            if e.code == 429 or e.code >= 500:
                wait = int(e.headers.get("Retry-After") or 2 ** attempt)
                print(f"  {e.code} from API, retrying in {wait}s (attempt {attempt}/{retries})", file=sys.stderr)
                time.sleep(wait)
                continue
            hints = {
                401: "API key missing, wrong, expired or revoked (check SKEDDA_API_KEY).",
                403: "This venue's plan does not include API access.",
                400: "Bad request - a parameter was rejected (the API validates strictly).",
            }
            raise SkeddaError(f"HTTP {e.code} for {path}: {hints.get(e.code, '')}\n{body}") from None
        except urllib.error.URLError as e:
            if attempt == retries:
                raise SkeddaError(f"Network error for {path}: {e}") from None
            time.sleep(2 ** attempt)
    raise SkeddaError(f"Giving up on {path} after {retries} attempts")


def fetch_all(path: str, params: list[tuple[str, str]], api_key: str) -> tuple[list[dict], str | None]:
    """Follow the forward-only cursor until paging.isLast. Returns (items, venue_timezone)."""
    items: list[dict] = []
    tz_name = None
    cursor = None
    while True:
        page_params = list(params) + [("page[pageSize]", str(PAGE_SIZE))]
        if cursor:
            page_params.append(("page[after]", cursor))
        body, _ = api_get(path, page_params, api_key)
        tz_name = tz_name or body.get("metadata", {}).get("timezone")
        items.extend(body.get("data", []))
        paging = body.get("paging") or {}
        if paging.get("isLast", True) or not paging.get("cursor"):
            return items, tz_name
        cursor = paging["cursor"]


# --------------------------------------------------------------------------- #
# Week maths
# --------------------------------------------------------------------------- #
def pick_week(tz: ZoneInfo) -> tuple[date, date]:
    ws = os.environ.get("WEEK_START", "").strip()
    if ws and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", ws):
        print(f"Ignoring WEEK_START '{ws}' (not a YYYY-MM-DD date); using the current week.")
        ws = ""
    if ws:
        monday = date.fromisoformat(ws)
        if monday.weekday() != 0:
            raise SystemExit(f"WEEK_START {ws} is not a Monday")
    else:
        today = datetime.now(tz).date()
        monday = today - timedelta(days=today.weekday())
        monday += timedelta(weeks=int(os.environ.get("WEEK_OFFSET", "0")))
    return monday, monday + timedelta(days=6)


def local_bound(d: date, t: dtime, tz: ZoneInfo) -> str:
    """ISO-8601 with the correct offset for that local instant (handles DST)."""
    return datetime.combine(d, t, tzinfo=tz).isoformat(timespec="seconds")


# --------------------------------------------------------------------------- #
# Space filter (which spaces belong to this calendar)
# --------------------------------------------------------------------------- #
def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text).casefold()


def choose_spaces(space_names: dict[str, str]) -> set[str] | None:
    """Return the ids of spaces to keep, or None when no filter is configured."""
    prefixes = [p.casefold() for p in os.environ.get("SPACES_PREFIX", "").split(";") if p.strip()]
    wanted_raw = [n.strip() for n in re.split(r"[;\n]", os.environ.get("SPACES_INCLUDE", "")) if n.strip()]
    wanted = {_norm(n): n for n in wanted_raw}
    if not prefixes and not wanted:
        return None

    keep: set[str] = set()
    matched_names: set[str] = set()
    for sid, name in space_names.items():
        if any(name.casefold().startswith(p) for p in prefixes):
            keep.add(sid)
        elif _norm(name) in wanted:
            keep.add(sid)
        if _norm(name) in wanted:
            matched_names.add(_norm(name))

    print("Spaces INCLUDED in this calendar:")
    for n in sorted(space_names[i] for i in keep):
        print(f"   + {n}")
    print("Spaces left out (belong to another calendar):")
    for n in sorted(space_names[i] for i in space_names if i not in keep):
        print(f"   - {n}")
    for key, original in wanted.items():
        if key not in matched_names:
            print(f"WARNING: SPACES_INCLUDE entry not found in Skedda: '{original}'", file=sys.stderr)
    if not keep:
        raise SkeddaError("The space filter matched no spaces at all, so the calendar would be empty. "
                          "Check SPACES_PREFIX / SPACES_INCLUDE. Spaces in Skedda: "
                          + "; ".join(sorted(space_names.values())))
    return keep


# --------------------------------------------------------------------------- #
# Mapping API occurrences -> calendar rows
# --------------------------------------------------------------------------- #
def space_sort_key(name: str) -> tuple[int, str]:
    # Court / room first, changing rooms ("öltöző") after it. The calendar picks
    # its colour group from the FIRST space, so the main space must come first.
    return (1 if "öltöző" in name.lower() else 0, name.lower())


def to_rows(occurrences: list[dict], space_names: dict[str, str], field_prefix: str,
            exclude_types: set[str], week_start: date, week_end: date,
            allowed_ids: set[str] | None = None) -> tuple[list[dict], str]:
    rows: list[dict] = []
    field_label = ""
    for o in occurrences:
        if str(o.get("type", "")).lower() in exclude_types:
            continue
        start, end = o["start"], o["end"]            # e.g. 2026-11-09T08:00:00+01:00 (venue-local)
        s_day, e_day = date.fromisoformat(start[:10]), date.fromisoformat(end[:10])
        # One block per calendar day: a booking 22:00 -> 02:00 becomes 22:00-23:59 on day 1
        # and 00:00-02:00 on day 2. Only days inside the exported week are kept.
        segments = []
        d = max(s_day, week_start)
        while d <= min(e_day, week_end):
            seg_s = start[:16] if d == s_day else f"{d.isoformat()}T00:00"
            seg_e = end[:16] if d == e_day else f"{d.isoformat()}T23:59"
            if seg_s < seg_e:                         # skips an empty piece when a booking ends exactly at 00:00
                segments.append((seg_s, seg_e))
            d += timedelta(days=1)
        if not segments:
            continue

        ids = [(sp.get("id") if isinstance(sp, dict) else sp) for sp in o.get("spaces", [])]
        if allowed_ids is not None:
            ids = [i for i in ids if i in allowed_ids]   # keep only this calendar's spaces
            if not ids:
                continue                                  # booking is entirely in another facility
        names = sorted({space_names.get(i, i) for i in ids}, key=space_sort_key)

        detail = ""
        for cf in o.get("customFields") or []:
            if str(cf.get("name", "")).lower().startswith(field_prefix.lower()):
                field_label = field_label or cf.get("name", "")
                val = cf.get("value")
                detail = ", ".join(map(str, val)) if isinstance(val, list) else ("" if val is None else str(val))
                break

        for seg_s, seg_e in segments:
            rows.append({
                "s": seg_s,
                "e": seg_e,
                "t": (o.get("title") or "").strip() or "(cím nélkül)",
                "sp": ", ".join(names),
                "d": detail,
            })
    rows.sort(key=lambda r: (r["s"], r["e"], r["t"]))
    return rows, field_label


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #
def render(model: dict, field_label: str) -> str:
    html = (HERE / "template.html").read_text(encoding="utf-8")
    # Escape '</' so booking titles can never close the <script> block.
    data_json = json.dumps(model, ensure_ascii=False).replace("</", "<\\/")
    placeholder = '/*__MODEL__*/{"updated":"","facilities":[]}'
    assert placeholder in html, "template.html does not match this generate_calendar.py - upload both files"
    html = html.replace(placeholder, data_json, 1)
    html = html.replace('/*__FIELD_LABEL__*/""', json.dumps(field_label or "Egyéb adat", ensure_ascii=False), 1)
    refresh = os.environ.get("AUTO_REFRESH_SECONDS", "").strip()
    if refresh.isdigit() and int(refresh) > 0:
        html = html.replace("<head>", f'<head><meta http-equiv="refresh" content="{int(refresh)}">', 1)
    return html


# --------------------------------------------------------------------------- #
def main() -> int:
    api_key = os.environ.get("SKEDDA_API_KEY", "").strip()
    if not api_key:
        print("SKEDDA_API_KEY is not set.", file=sys.stderr)
        return 2

    tz = ZoneInfo(os.environ.get("VENUE_TZ", "Europe/Budapest"))
    week_start, _ = pick_week(tz)
    weeks = [week_start, week_start + timedelta(days=7)]          # current week + next week
    print(f"Weeks: {weeks[0]} .. {weeks[0] + timedelta(days=6)}  and  {weeks[1]} .. {weeks[1] + timedelta(days=6)} ({tz.key})")

    # 1) space id -> name (one small call; includes assigned spaces and add-ons)
    assets, venue_tz = fetch_all("assets", [], api_key)
    space_names = {a["id"]: a["name"] for a in assets}
    print(f"Spaces in Skedda: {len(space_names)}")
    allowed_ids = choose_spaces(space_names)
    if venue_tz and venue_tz != tz.key:
        print(f"WARNING: venue time zone is {venue_tz} but VENUE_TZ is {tz.key}", file=sys.stderr)

    # 2) ONE read for both weeks (14 days, well under the 31-day limit; offsets mandatory)
    params = [
        ("filter[dateTimeFrom]", local_bound(weeks[0], dtime(0, 0, 0), tz)),
        ("filter[dateTimeTo]", local_bound(weeks[1] + timedelta(days=6), dtime(23, 59, 59), tz)),
        ("sort[field]", "start"),
        ("sort[direction]", "asc"),
    ]
    occ, _ = fetch_all("booking-occurrences", params, api_key)
    print(f"Occurrences returned: {len(occ)}")

    # 3) split into facilities x weeks
    if allowed_ids is None:
        facilities = [("all", os.environ.get("FACILITY_A_NAME", "Összes"), None)]
    else:
        facilities = [
            ("multi", os.environ.get("FACILITY_A_NAME", "Multicsarnok"), allowed_ids),
            ("edzo", os.environ.get("FACILITY_B_NAME", "Edzőcsarnok"), set(space_names) - allowed_ids),
        ]
    exclude = {t.strip().lower() for t in os.environ.get("EXCLUDE_TYPES", "").split(",") if t.strip()}
    prefix = os.environ.get("CUSTOM_FIELD_PREFIX", "Melyik aj")
    model_facilities, field_label = [], ""
    for key, label, ids in facilities:
        wk_out = []
        for ws in weeks:
            rows, fl = to_rows(occ, space_names, prefix, exclude, ws, ws + timedelta(days=6), ids)
            field_label = field_label or fl
            wk_out.append({"start": ws.isoformat(), "rows": rows})
            print(f"  {label:<14} week {ws}: {len(rows)} blocks")
        model_facilities.append({"key": key, "label": label, "weeks": wk_out})
    model = {"updated": datetime.now(tz).strftime("%Y.%m.%d %H:%M"), "facilities": model_facilities}

    html = render(model, field_label)
    out = Path(os.environ.get("OUTPUT_DIR", "site"))
    out.mkdir(parents=True, exist_ok=True)
    main_name = os.environ.get("OUTPUT_NAME", "index.html")
    (out / main_name).write_text(html, encoding="utf-8")
    dated = out / f"Heti_naptar_{weeks[0]:%Y_%m_%d}.html"
    dated.write_text(html, encoding="utf-8")
    print(f"Wrote {out / main_name} and {dated.name} ({len(html) // 1024} KB)")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SkeddaError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)
