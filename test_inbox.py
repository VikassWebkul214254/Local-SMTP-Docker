"""Run with python test_inbox.py. Uses its own temporary database and ports."""

import json
import smtplib
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from base64 import b64decode
from contextlib import contextmanager
from email.message import EmailMessage
from email.policy import SMTP
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

from inbox import render_preview

HOST = "127.0.0.1"
SERVER = Path(__file__).resolve().with_name("inbox.py")
HTTP = build_opener(ProxyHandler({}))  # Keep local requests off any system proxy.
BADGE_PNG = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
             "+A8AAQUBAScY42YAAAAASUVORK5CYII=")


@contextmanager
def running_inbox(database):
    with socket.socket() as smtp, socket.socket() as web:
        smtp.bind((HOST, 0))
        web.bind((HOST, 0))
        smtp_port = smtp.getsockname()[1]
        web_port = web.getsockname()[1]

    def get(path="", *, with_headers=False):
        url = f"http://{HOST}:{web_port}/api/messages{path}"
        with HTTP.open(url, timeout=3) as response:
            body = response.read()
            return (body, response.headers) if with_headers else body

    process = subprocess.Popen([
        sys.executable, str(SERVER), "--smtp-port", str(smtp_port),
        "--web-port", str(web_port), "--db", str(database),
    ])
    try:
        deadline = time.monotonic() + 10
        while True:
            if process.poll() is not None:
                raise RuntimeError("Inbox exited during startup")
            try:
                get()
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
        yield smtp_port, get
    finally:
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


class InboxTest(unittest.TestCase):
    def test_capture_and_restart(self):
        recipients = ["alice@example.test", "bob@example.test"]
        mail = EmailMessage(policy=SMTP)
        mail["From"] = "app@example.test"
        mail["To"] = recipients[0]  # Second recipient exists only in the SMTP envelope.
        mail["Subject"] = "Your verification code ✓"
        mail.set_content("Code 246810\n.\n..last line")
        mail.add_alternative("<p>Code <b>246810</b></p>", subtype="html")
        raw = mail.as_bytes()

        with tempfile.TemporaryDirectory() as folder:
            database = Path(folder) / "test.db"
            with running_inbox(database) as (port, get):
                self.assertEqual(json.loads(get()), [])
                with smtplib.SMTP(HOST, port, timeout=5) as client:
                    self.assertEqual(client.sendmail(mail["From"], recipients, raw), {})

                summary, = json.loads(get())
                self.assertIsInstance(summary["id"], int)
                self.assertEqual(summary["subject"], mail["Subject"])
                self.assertEqual(summary["sender"], mail["From"])
                self.assertEqual(summary["recipients"], recipients)
                self.assertIsInstance(summary["received_at"], str)
                path = f"/{summary['id']}"
                detail = json.loads(get(path))
                for field in ("id", "subject", "sender", "recipients", "received_at"):
                    self.assertEqual(detail[field], summary[field])
                self.assertEqual(detail["text"].splitlines(), ["Code 246810", ".", "..last line"])
                self.assertEqual(detail["html"].strip(), "<p>Code <b>246810</b></p>")
                self.assertIn(b"<b>246810</b>", get(path + "/preview"))
                self.assertEqual(get(path + "/raw"), raw)

            with running_inbox(database) as (_, get):
                self.assertEqual(json.loads(get()), [summary])
                self.assertEqual(get(path + "/raw"), raw)
                self.assertIn(b"<b>246810</b>", get(path + "/preview"))

    def test_registration_preview(self):
        mail = EmailMessage(policy=SMTP)
        mail["From"] = "shop@example.test"
        mail["To"] = "customer@example.test"
        mail["Subject"] = "New Customer Registration"
        mail.set_content("""<!doctype html><html><head>
            <meta http-equiv="refresh" content="1;url=https://example.test">
            <link rel="preconnect" href="https://example.test">
            <style>h1 { color: navy }</style></head><body>
            <h1>Welcome!</h1><a href="https://example.test">Visit</a>
            <img src="cid:badge%40example.test" alt="Badge">
            <img src="https://example.test/pixel" onerror="alert(1)">
            <script>window.alert(1)</script></body></html>""", subtype="html")
        mail.add_related(b64decode(BADGE_PNG), maintype="image", subtype="png",
                         cid="<badge@example.test>", disposition="inline")
        raw = mail.as_bytes()
        with tempfile.TemporaryDirectory() as folder:
            with running_inbox(Path(folder) / "test.db") as (port, get):
                with smtplib.SMTP(HOST, port, timeout=5) as client:
                    client.sendmail(mail["From"], [mail["To"]], raw)
                body, headers = get("/1/preview", with_headers=True)
                self.assertEqual(headers.get_content_type(), "text/html")
                directives = {d.strip() for d in headers["Content-Security-Policy"].split(";")}
                for rule in ("sandbox", "script-src 'none'", "default-src 'none'", "img-src data:"):
                    self.assertIn(rule, directives)
                preview = body.decode()
                self.assertIn("<h1>Welcome!</h1>", preview)
                self.assertIn("color: navy", preview)
                self.assertIn("data:image/png;base64," + BADGE_PNG, preview)
                for blocked in ("http-equiv", "preconnect", "https://", "onerror", "<script", "alert(1)"):
                    self.assertNotIn(blocked, preview)
                self.assertIn("https://example.test/pixel", json.loads(get("/1"))["html"])
                self.assertEqual(get("/1/raw"), raw)

    def test_responsive_preview(self):
        mail = EmailMessage(policy=SMTP)
        mail.set_content("""<html><head><title>Order receipt</title>
            <style media="screen and (max-width: 500px)">button { display: block }</style>
            <style>@media (width < 500px) { td { display: block } }</style>
            </head><body><table width="600"><tr><td>
            <button style="color: navy" onclick="alert(1)">Confirm</button>
            </td></tr></table></body></html>""", subtype="html")
        preview = render_preview(mail.as_bytes()).decode()
        self.assertIn("<title>Order receipt</title>", preview)
        self.assertIn('<style media="screen and (max-width: 500px)">', preview)
        self.assertIn("@media (width < 500px)", preview)
        self.assertIn('<table width="600"><tr><td>', preview)
        self.assertIn('<button style="color: navy">Confirm</button>', preview)
        self.assertNotIn("onclick", preview)

    def test_attached_email_cannot_replace_preview_image(self):
        mail = EmailMessage(policy=SMTP)
        mail.set_content('<img src="cid:logo@example.test">', subtype="html")
        mail.add_related(b64decode(BADGE_PNG), maintype="image", subtype="png",
                         cid="<logo@example.test>")
        attached = EmailMessage(policy=SMTP)
        attached.set_content("Attached message")
        attached.add_related(b"other logo", maintype="image", subtype="png",
                             cid="<logo@example.test>")
        mail.add_attachment(attached)
        preview = render_preview(mail.as_bytes()).decode()
        self.assertIn("data:image/png;base64," + BADGE_PNG, preview)


if __name__ == "__main__":
    unittest.main()
