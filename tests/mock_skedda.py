"""Tiny local stand-in for the Skedda API, used to test generate_calendar.py offline.

Serves /api/v1/assets and /api/v1/booking-occurrences with the documented
envelope, cursor paging, strict parameter validation and bearer auth.
Seeded from an existing calendar HTML (its `const DATA=[...]`)."""
import json, random, re, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs
from datetime import datetime, timedelta

SEED_HTML, PORT, KEY = sys.argv[1], int(sys.argv[2]), "test-key"
src = open(SEED_HTML, encoding="utf-8").read()
DATA = json.loads(re.search(r"const DATA=(\[.*?\]);", src, re.S).group(1))

names = sorted({n for e in DATA for n in e["sp"].split(", ")})
random.Random(1).shuffle(names)                       # ids in arbitrary order on purpose
ASSETS = [{"id": f"us_ast_{i+1}", "name": n, "category": "bookable", "description": None,
           "images": [], "assignedTo": None, "addOnConfig": None,
           "attributes": {"type": None, "tags": [], "capacity": None}} for i, n in enumerate(names)]
ID = {a["name"]: a["id"] for a in ASSETS}

def off(s):  # Budapest winter offset for the sample week
    return s + ":00+01:00"

OCC = []
for i, e in enumerate(DATA):
    ids = [ID[n] for n in e["sp"].split(", ")]
    random.Random(i).shuffle(ids)
    OCC.append({"bookingId": f"us_bkg_{i}", "venueId": "v", "holder": {"id": "u"}, "spaces": [{"id": x} for x in ids],
                "title": e["t"], "type": "internal", "createdBy": {"id": "u"}, "lastModifiedBy": {"id": "u"},
                "createdTime": None, "lastModifiedTime": None,
                "customFields": ([{"id": "cfDoor", "name": "Melyik ajtón mehet be?", "value": e["d"]}] if e["d"] else
                                 [{"id": "cfDoor", "name": "Melyik ajtón mehet be?", "value": None}]),
                "addOns": [], "conference": None, "start": off(e["s"]), "end": off(e["e"]), "checkedIn": False})
# edge cases (not in the sample week's expected output unless noted)
OCC.append({**OCC[0], "bookingId": "x1", "title": None, "start": "2026-11-12T20:00:00+01:00", "end": "2026-11-12T21:00:00+01:00", "customFields": []})          # no title -> placeholder
OCC.append({**OCC[0], "bookingId": "x2", "title": "</script><b>x", "start": "2026-11-12T21:00:00+01:00", "end": "2026-11-12T22:00:00+01:00", "customFields": []})  # script injection
OCC.append({**OCC[0], "bookingId": "x3", "title": "Overnight", "start": "2026-11-13T22:00:00+01:00", "end": "2026-11-14T02:00:00+01:00", "customFields": []})       # crosses midnight
OCC.append({**OCC[0], "bookingId": "x4", "title": "Next week", "start": "2026-11-16T10:00:00+01:00", "end": "2026-11-16T11:00:00+01:00", "customFields": []})      # outside week
OCC.sort(key=lambda o: o["start"])

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, code, body):
        b = json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def err(self, code, typ, title):
        self.send(code, {"metadata": {"timezone": "Europe/Budapest"}, "errors": [{"type": typ, "title": title, "status": code, "requestId": "r"}]})
    def do_GET(self):
        if self.headers.get("Authorization") != f"Bearer {KEY}":
            return self.err(401, "auth_invalid_token", "bad key")
        u = urlparse(self.path); q = parse_qs(u.query)
        allowed = {"filter[dateTimeFrom]", "filter[dateTimeTo]", "sort[field]", "sort[direction]", "page[after]", "page[pageSize]"}
        if u.path.endswith("/booking-occurrences"):
            bad = set(q) - allowed
            if bad: return self.err(400, "invalid_param", f"unknown {bad}")
            try:
                a = datetime.fromisoformat(q["filter[dateTimeFrom]"][0]); b = datetime.fromisoformat(q["filter[dateTimeTo]"][0])
            except Exception: return self.err(400, "invalid_param", "bad date")
            if a.tzinfo is None or b.tzinfo is None: return self.err(400, "invalid_param", "offset required")
            if b - a > timedelta(days=31): return self.err(400, "invalid_param", ">31 days")
            items = [o for o in OCC if a <= datetime.fromisoformat(o["end"]) and datetime.fromisoformat(o["start"]) <= b]
        elif u.path.endswith("/assets"):
            items = ASSETS
        else:
            return self.err(404, "not_found", "nope")
        size = int(q.get("page[pageSize]", ["100"])[0]); after = int(q["page[after]"][0]) if "page[after]" in q else 0
        page = items[after:after + size]; last = after + size >= len(items)
        self.send(200, {"metadata": {"timezone": "Europe/Budapest"}, "data": page,
                        "paging": {"cursor": str(after + len(page)), "pageSize": len(page), "isLast": last}})

HTTPServer(("127.0.0.1", PORT), H).serve_forever()
