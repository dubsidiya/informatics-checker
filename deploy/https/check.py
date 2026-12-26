#!/usr/bin/env python3
"""Verify the public classroom entry points without logging in or posting work."""
import json
import os
import ssl
import sys
import time
from http.client import HTTPConnection, HTTPSConnection
from pathlib import Path


HOST = "77.90.25.82"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    path = "/control?source=bookmark"
    conn = HTTPConnection(HOST, timeout=12)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        require(response.status == 308 and response.getheader("Location") == f"https://{HOST}{path}",
                "HTTP redirect did not preserve the path and query")
    finally:
        conn.close()
    print("ok  HTTP redirect")

    transfer = {}
    for extension in ("html", "css", "js"):
        route = "/static/draft-transfer." + extension
        conn = HTTPConnection(HOST, timeout=12)
        try:
            conn.request("GET", route)
            reply = conn.getresponse()
            require(reply.status == 200 and not reply.getheader("Set-Cookie"), f"Invalid recovery asset {route}")
            require("connect-src 'none'" in reply.getheader("Content-Security-Policy", "")
                    and reply.getheader("Cache-Control") == "no-store", "Missing recovery restrictions")
            transfer[route] = reply.read()
        finally:
            conn.close()

    context = ssl.create_default_context()
    # A standalone python.org build on macOS may ship an empty OpenSSL
    # trust store. Respect custom trust settings and always verify the IP.
    if (sys.platform == "darwin" and not context.cert_store_stats()["x509_ca"]
            and "SSL_CERT_FILE" not in os.environ and "SSL_CERT_DIR" not in os.environ
            and Path("/etc/ssl/cert.pem").is_file()):
        context.load_verify_locations(cafile="/etc/ssl/cert.pem")
    conn = HTTPSConnection(HOST, context=context, timeout=12)
    try:
        conn.connect()
        expiry = conn.sock.getpeercert()["notAfter"]
        require(ssl.cert_time_to_seconds(expiry) > time.time() + 86400,
                "Less than one day left on certificate, check informatics-certbot.timer")
        print("ok  trusted HTTPS", conn.sock.version(), "expires", expiry)

        def fetch(route):
            conn.request("GET", route)
            reply = conn.getresponse()
            body = reply.read()
            require(reply.status == 200, f"{route} returned {reply.status}")
            return body

        for route, content in transfer.items():
            require(content and fetch(route) == content, f"Unexpected recovery asset {route}")
        print("ok  isolated draft recovery files match trusted HTTPS")
        ready = json.loads(fetch("/readyz"))
        require(ready["ok"] is True, "Application not ready")
        print("ok  ready", ready["version"])
        routes = ["/control", "/teacher"]
        if json.loads(fetch("/api/site"))["practice"]:
            routes.extend(["/", "/playground"])
        for route in routes:
            require(b"/static/" in fetch(route), f"Invalid page at {route}")
            print("ok ", route)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
