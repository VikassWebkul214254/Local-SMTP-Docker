"""Verify both internal listeners without creating an email."""
from http.client import HTTPConnection
from smtplib import SMTP

with SMTP("127.0.0.1", 1025, local_hostname="localhost", timeout=2) as client:
    if client.noop()[0] != 250:
        raise SystemExit("SMTP check failed")

web = HTTPConnection("127.0.0.1", 8025, timeout=2)
try:
    web.request("GET", "/")
    response = web.getresponse()
    if response.status != 200 or b"Local Inbox" not in response.read():
        raise SystemExit("Inbox check failed")
finally:
    web.close()
