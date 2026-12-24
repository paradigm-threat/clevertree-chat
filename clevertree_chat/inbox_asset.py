"""Fetch passive resources explicitly referenced by an authorized Inbox preview."""

import base64
import http.client
import ipaddress
import re
import socket
from html.parser import HTMLParser
from urllib.parse import urlsplit

IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp", "image/avif"}
MAX_IMAGE = 1024 * 1024
MAX_STYLESHEET = 64 * 1024


class _ResourceReferences(HTMLParser):
    def __init__(self):
        super().__init__()
        self.images = set()
        self.stylesheets = set()

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "img" and fields.get("src"):
            self.images.add(fields["src"].strip())
        if tag == "link" and fields.get("href") and "stylesheet" in (fields.get("rel") or "").lower().split():
            self.stylesheets.add(fields["href"].strip())


def referenced(message, url, kind):
    refs = _ResourceReferences()
    refs.feed(message.get("html") or "")
    if kind == "stylesheet":
        return url in refs.stylesheets
    markdown = message.get("body") or ""
    return url in refs.images or url in re.findall(r"!\[[^\]\n]*\]\(\s*([^\s)]+)", markdown)


def _public_ipv4(host):
    # Validate all answers, and use that address for the socket. TLS still
    # verifies the original hostname. Redirects are handled as failures.
    answers = socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)
    addresses = [ipaddress.IPv4Address(answer[4][0]) for answer in answers]
    if not addresses or any(not address.is_global or address.is_multicast for address in addresses):
        raise ValueError("non-public address")
    return str(addresses[0])


class _PublicHTTPSConnection(http.client.HTTPSConnection):
    def connect(self):
        address = _public_ipv4(self.host)
        sock = socket.create_connection((address, 443), timeout=self.timeout)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


def fetch(url, kind):
    try:
        if (
            not isinstance(url, str) or len(url) > 4096
            or any(ord(ch) < 33 or ord(ch) > 126 or ch == chr(92) for ch in url)
        ):
            raise ValueError("invalid resource location")
        endpoint = urlsplit(url)
        host = endpoint.hostname
        if (
            endpoint.scheme != "https" or not host or endpoint.username is not None
            or endpoint.port not in (None, 443)
            or not re.fullmatch(r"[a-z0-9.-]+", host)
        ):
            raise ValueError("unsupported resource location")
        allowed = IMAGE_TYPES if kind == "image" else {"text/css"}
        limit = MAX_IMAGE if kind == "image" else MAX_STYLESHEET
        target = endpoint.path or "/"
        if endpoint.query:
            target += "?" + endpoint.query
        connection = _PublicHTTPSConnection(host, timeout=4)
        try:
            connection.request("GET", target, headers={"Accept": ", ".join(sorted(allowed))})
            response = connection.getresponse()
            mime = response.headers.get_content_type()
            if response.status != 200 or mime not in allowed:
                return {"ok": False, "error": "mail_asset_unavailable"}
            content = response.read(limit + 1)
            if len(content) > limit:
                return {"ok": False, "error": "mail_asset_too_large"}
            return {"ok": True, "mime": mime, "data": base64.b64encode(content).decode("ascii")}
        finally:
            connection.close()
    except (OSError, ValueError, http.client.HTTPException):
        return {"ok": False, "error": "mail_asset_unavailable"}
