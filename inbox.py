"""Local SMTP catcher with an optional container network binding."""
import argparse
import asyncio
import json
import os
import re
import smtplib
import sqlite3
from base64 import b64encode
from contextlib import closing
from datetime import datetime, timezone
from email import policy
from email.message import EmailMessage
from email.parser import BytesHeaderParser, BytesParser
from html import escape
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from aiosmtpd.controller import Controller

HOST = "127.0.0.1"
HERE = Path(__file__).resolve().parent
MAX_SIZE = 5 * 1024 * 1024
KEEP = 100


class Capture:
    """aiosmtpd calls this hook after it receives a complete DATA block."""
    def __init__(self, store):
        self.store = store

    async def handle_DATA(self, server, session, envelope):
        try:
            # Save the actual SMTP envelope, including recipients hidden by Bcc.
            await asyncio.to_thread(
                self.store.save, envelope.mail_from,
                list(envelope.rcpt_tos), envelope.original_content,
            )
        except (OSError, sqlite3.Error, UnicodeError):
            return "451 4.3.0 Cannot save message locally"
        # The transaction has committed. No outbound delivery or relay.
        return "250 2.0.0 Captured locally"


class Store:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                received_at TEXT, sender TEXT, recipients TEXT,
                subject TEXT, size INTEGER, raw BLOB
            )""")

    def save(self, sender, recipients, raw):
        received = datetime.now(timezone.utc).isoformat()
        try:
            headers = BytesHeaderParser(policy=policy.default).parsebytes(raw)
            subject = str(headers.get("Subject", ""))[:500] or "(no subject)"
        except Exception:
            # Keep a malformed test message available for raw download.
            subject = "(unreadable subject)"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""INSERT INTO messages
                (received_at, sender, recipients, subject, size, raw)
                VALUES (?, ?, ?, ?, ?, ?)""",
                (received, sender, json.dumps(recipients), subject, len(raw), raw))
            db.execute("""DELETE FROM messages WHERE id IN
                (SELECT id FROM messages ORDER BY id DESC LIMIT -1 OFFSET ?)""", (KEEP,))

    def read(self, message_id=None):
        # Avoid fetching bodies when the browser refreshes the list.
        query = "SELECT id, received_at, sender, recipients, subject, size"
        if message_id is None:
            query += " FROM messages ORDER BY id DESC"
            args = ()
        else:
            query += ", raw FROM messages WHERE id = ?"
            args = (message_id,)
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            result = [dict(row) for row in db.execute(query, args)]
        for item in result:
            item["recipients"] = json.loads(item["recipients"])
        return result


# Keep email markup in a separate document. The iframe and response CSP both
# sandbox it, even if someone opens the preview URL directly in a new tab.
PREVIEW_CSP = (
    "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
    "script-src 'none'; connect-src 'none'; object-src 'none'; frame-src 'none'; "
    "frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
)


def preview_images(part):
    """Keep CID lookups within this email. walk() also visits attached messages."""
    if part.get_content_maintype() == "image":
        yield part
    elif part.get_content_maintype() == "multipart" and not part.is_attachment():
        for child in part.iter_parts():
            yield from preview_images(child)


class PreviewHTML(HTMLParser):
    """Rebuild display elements only. Exclude links, active tags and event attributes."""
    tags = set("""
        html head title body style div span section header footer article main aside address
        h1 h2 h3 h4 h5 h6 p br hr blockquote center pre code kbd samp sub sup b u i s em
        a strong del ins small big strike mark abbr cite q bdi bdo wbr font tt time
        ul ol li dl dt dd table thead tbody tfoot tr th td caption colgroup col
        img picture figure figcaption details summary button
    """.split())
    attrs = set("""
        id class style lang dir title role aria-label aria-hidden align valign width height
        border bordercolor bgcolor cellpadding cellspacing colspan rowspan scope nowrap
        face color size alt hspace vspace hidden type start value open
    """.split())
    formats = {"image/png", "image/jpeg", "image/gif", "image/webp", "image/avif"}

    def __init__(self, message):
        super().__init__()
        self.out = ['<!doctype html><meta charset="utf-8">',
                    '<meta name="viewport" content="width=device-width,initial-scale=1">',
                    '<style>:where(img,table){max-width:100%}:where(body){overflow-wrap:anywhere}</style>']
        self.remaining = MAX_SIZE * 2
        self.images = {}
        for part in preview_images(message):
            cid = str(part.get("Content-ID", "")).strip("<> ")
            mime = part.get_content_type()
            if cid and mime in self.formats:
                data = part.get_payload(decode=True) or b""
                self.images[cid] = f"data:{mime};base64," + b64encode(data).decode("ascii")

    def image_source(self, value):
        if value[:4].lower() == "cid:":
            value = self.images.get(unquote(value[4:]).strip("<> "), "")
        if (len(value) <= self.remaining and
                re.match(r"data:image/(?:png|jpeg|gif|webp|avif);base64,", value, re.I)):
            self.remaining -= len(value)
            return value
        return ""

    def handle_starttag(self, tag, attrs):
        if tag not in self.tags:
            return
        self.out.append("<" + tag)
        for key, value in attrs:
            value = value or ""
            if tag == "img" and key == "src":
                value = self.image_source(value.strip())
                if not value:
                    continue
            elif key not in self.attrs and not (tag == "style" and key == "media"):
                continue
            self.out.append(f' {key}="{escape(value)}"')
        self.out.append(">")

    def handle_endtag(self, tag):
        if tag in self.tags and tag not in {"br", "hr", "img", "col", "wbr"}:
            self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if self.cdata_elem == "script":
            return
        if self.cdata_elem == "style":
            # Escape end tags without changing comparisons in CSS media queries.
            self.out.append(data.replace("</", r"\3c /"))
        else:
            self.out.append(escape(data, quote=False))


def render_preview(raw):
    try:
        message = BytesParser(policy=policy.default).parsebytes(raw)
        part = message.get_body(preferencelist=("html",))
        if part is None:
            return b"<p>This message has no HTML part. Use Text instead.</p>"
        parser = PreviewHTML(message)
        parser.feed(decode_part(part))
        parser.close()
        return "".join(parser.out).encode("utf-8", "replace")
    except Exception:
        # Do not fall back to inserting the original untrusted HTML.
        return b"<p>Preview unavailable. Check HTML source or download the .eml.</p>"


def decode_part(part):
    try:
        return part.get_content(errors="replace")
    except (LookupError, UnicodeError, ValueError):
        return (part.get_payload(decode=True) or b"").decode("utf-8", "replace")


def unpack(raw):
    """Decode MIME only when opening a message. Never execute email HTML."""
    result = dict(text="", html="", headers="", attachments=[])
    try:
        message = BytesParser(policy=policy.default).parsebytes(raw)
        result["headers"] = "\n".join(f"{k}: {v}" for k, v in message.items())
        for key, kind in (("text", "plain"), ("html", "html")):
            part = message.get_body(preferencelist=(kind,))
            if part:
                result[key] = decode_part(part)
        result["attachments"] = [
            part.get_filename() or part.get_content_type()
            for part in message.walk() if part.is_attachment() or part.get_filename()
        ]
    except Exception:
        result["warning"] = "Some MIME data could not be decoded. Download the original .eml to inspect it."
    return result


class InboxUI(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Do not log inbox reads or message content.

    def reply(self, data, mime="application/json", status=200, filename=None, preview=False):
        if mime == "application/json":
            data = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", PREVIEW_CSP if preview else
                         "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; img-src data:; "
                         "connect-src 'self'; frame-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        port = self.server.server_port
        ports = {port, self.server.published_port}
        allowed = {f"{host}:{p}" for p in ports for host in (HOST, "localhost")}
        if self.server.in_container:
            allowed.add(f"inbox:{port}")
        if 80 in ports:
            allowed.update({HOST, "localhost"})
        if self.headers.get("Host", "").lower() not in allowed:
            return self.reply({"error": "Invalid host"}, status=403)

        path = urlsplit(self.path).path
        if path == "/":
            return self.reply(self.server.page, "text/html; charset=utf-8")
        if path == "/inbox.js":
            return self.reply(self.server.script, "text/javascript; charset=utf-8")
        if path == "/api/messages":
            return self.reply(self.server.store.read())
        match = re.fullmatch(r"/api/messages/([0-9]{1,18})(/raw|/preview)?", path)
        if match:
            rows = self.server.store.read(int(match[1]))
            if rows:
                item = rows[0]
                raw = item.pop("raw")
                if match[2] == "/preview":
                    return self.reply(render_preview(raw), "text/html; charset=utf-8", preview=True)
                if match[2] == "/raw":
                    return self.reply(raw, "message/rfc822", filename=f"mail-{item['id']}.eml")
                return self.reply({**item, **unpack(raw)})
        self.reply({"error": "Not found"}, status=404)


def demo(port):
    """Act as a local application using a real SMTP client."""
    mail = EmailMessage()
    mail["From"] = "demo@example.test"
    mail["To"] = "dev@example.test"
    mail["Subject"] = "Your test verification code"
    mail.set_content("Hi there,\n\nYour test code is 482193.\n\nThis message was captured on your computer.")
    mail.add_alternative("<p>Your test code is <b>482193</b>.</p>", subtype="html")
    with smtplib.SMTP(HOST, port, timeout=5) as client:
        client.send_message(mail)


def main():
    parser = argparse.ArgumentParser(description="Local development inbox")
    parser.add_argument("--smtp-port", type=int, default=1025)
    parser.add_argument("--web-port", type=int, default=8025)
    parser.add_argument("--db", type=Path, default=HERE / "inbox.sqlite3")
    parser.add_argument("--demo", action="store_true", help="send a sample email at startup")
    parser.add_argument("--demo-if-empty", action="store_true", help="send a sample only into an empty inbox")
    parser.add_argument("--container", action="store_true",
                        help="listen on all IPv4 interfaces inside Docker only")
    args = parser.parse_args()
    if not (1 <= args.smtp_port <= 65535 and 1 <= args.web_port <= 65535
            and args.smtp_port != args.web_port):
        parser.error("Choose two different ports between 1 and 65535.")

    # Docker forwards host ports to the container's network interface.
    # Keep the demo client on loopback and bind published ports on the host to loopback.
    bind = "0.0.0.0" if args.container else HOST
    public_smtp, public_web = args.smtp_port, args.web_port
    if args.container:
        try:
            public_smtp = int(os.getenv("INBOX_SMTP_PORT", args.smtp_port))
            public_web = int(os.getenv("INBOX_WEB_PORT", args.web_port))
        except ValueError:
            parser.error("Published ports must be numbers.")
        if not (1 <= public_smtp <= 65535 and 1 <= public_web <= 65535 and public_smtp != public_web):
            parser.error("Choose two different published ports between 1 and 65535.")
    store = Store(args.db)
    smtp = Controller(Capture(store), hostname=bind, port=args.smtp_port,
                      server_hostname="localhost", data_size_limit=MAX_SIZE)
    with ThreadingHTTPServer((bind, args.web_port), InboxUI) as web:
        web.store = store
        web.published_port = public_web
        web.in_container = args.container
        web.page = (HERE / "index.html").read_bytes().replace(b"{{SMTP_PORT}}", str(public_smtp).encode())
        web.script = (HERE / "inbox.js").read_bytes()
        smtp.start()
        try:
            if args.demo or (args.demo_if_empty and not store.read()):
                demo(args.smtp_port)
            print(f"SMTP   {HOST}:{public_smtp}  (no login, no TLS)")
            print(f"Inbox  http://{HOST}:{public_web}/", flush=True)
            web.serve_forever()
        finally:
            smtp.stop()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
    except (OSError, sqlite3.Error) as exc:
        raise SystemExit(f"Cannot start local inbox: {exc}\nCheck file access and ports. "
                         "Try --smtp-port 1026 --web-port 8026 if the ports are busy.")
