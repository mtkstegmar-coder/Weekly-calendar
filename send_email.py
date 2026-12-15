#!/usr/bin/env python3
"""
Send the generated weekly calendars (current + next week) by e-mail.

Standard library only. Reads the files Heti_naptar_YYYY_MM_DD.html from OUTPUT_DIR
(default ./site) and attaches them. If SMTP_HOST is not set, it does nothing.

Environment variables
---------------------
SMTP_HOST      e.g. smtp.gmail.com                    (required to send)
SMTP_PORT      587 (STARTTLS, default) or 465 (SSL) or 25
SMTP_USER      login name (often the e-mail address)
SMTP_PASSWORD  password / app password
MAIL_FROM      sender address (default: SMTP_USER)
MAIL_TO        one or more recipients, separated by comma or semicolon
PAGES_URL      optional base URL of the published calendar, added to the body
OUTPUT_DIR     default ./site
"""
from __future__ import annotations

import os
import re
import smtplib
import ssl
import sys
from email.message import EmailMessage
from pathlib import Path


def find_calendars(out: Path) -> list[Path]:
    return sorted(out.glob("Heti_naptar_????_??_??.html"))


def week_label(path: Path) -> str:
    y, m, d = re.search(r"(\d{4})_(\d{2})_(\d{2})", path.name).groups()
    return f"{y}.{m}.{d}"


def build_message(files: list[Path], sender: str, recipients: list[str], pages_url: str = "") -> EmailMessage:
    labels = [week_label(f) for f in files]
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = ", ".join(recipients)
    msg["Subject"] = "Heti naptár – " + " és ".join(f"{l}. hét" for l in labels)

    lines = ["Szia!", "",
             "Mellékelve a heti foglalási naptár (aktuális és következő hét):"]
    lines += [f"  • {week_label(f)}. hétfővel kezdődő hét – {f.name}" for f in files]
    lines += ["", "A mellékletek önálló HTML fájlok: mentsd le és nyisd meg böngészőben.",
              "Egy foglalás fölé víve az egeret (vagy rákoppintva) megjelennek a részletek."]
    if pages_url:
        base = pages_url.rstrip("/")
        lines += ["", "Online verzió (mindig a friss állapot):",
                  f"  Aktuális hét:   {base}/", f"  Következő hét:  {base}/kovetkezo-het.html"]
    lines += ["", "Ez egy automatikus üzenet."]
    msg.set_content("\n".join(lines))

    for f in files:
        msg.add_attachment(f.read_bytes(), maintype="text", subtype="html", filename=f.name)
    return msg


def send(msg: EmailMessage, host: str, port: int, user: str, password: str, recipients: list[str]) -> None:
    ctx = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=ctx, timeout=60) as s:
            if user:
                s.login(user, password)
            s.send_message(msg, to_addrs=recipients)
    else:
        with smtplib.SMTP(host, port, timeout=60) as s:
            s.ehlo()
            if s.has_extn("starttls"):
                s.starttls(context=ctx)
                s.ehlo()
            elif user:
                raise smtplib.SMTPException("server does not offer STARTTLS; refusing to send the password unencrypted")
            if user:
                s.login(user, password)
            s.send_message(msg, to_addrs=recipients)


def main() -> int:
    host = os.environ.get("SMTP_HOST", "").strip()
    if not host:
        print("SMTP_HOST not set - e-mail step skipped.")
        return 0
    recipients = [r.strip() for r in re.split(r"[,;]", os.environ.get("MAIL_TO", "")) if r.strip()]
    if not recipients:
        print("ERROR: MAIL_TO is empty.", file=sys.stderr)
        return 1
    files = find_calendars(Path(os.environ.get("OUTPUT_DIR", "site")))
    if not files:
        print("ERROR: no Heti_naptar_*.html files found to send.", file=sys.stderr)
        return 1

    user = os.environ.get("SMTP_USER", "").strip()
    sender = os.environ.get("MAIL_FROM", "").strip() or user
    port = int(os.environ.get("SMTP_PORT", "").strip() or 587)
    msg = build_message(files, sender, recipients, os.environ.get("PAGES_URL", "").strip())
    try:
        send(msg, host, port, user, os.environ.get("SMTP_PASSWORD", ""), recipients)
    except (smtplib.SMTPException, OSError) as e:
        print(f"ERROR: could not send e-mail: {e}", file=sys.stderr)
        return 1
    print(f"Sent {len(files)} calendar(s) to {len(recipients)} recipient(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
