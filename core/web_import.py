"""Fetch public HTTP(S) pages with DNS pinning and bounded responses."""
import http.client
import ipaddress
import socket
import ssl
from urllib.parse import urlsplit

MAX_BYTES = 5 * 1024 * 1024

def fetch_page(url: str) -> bytes:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password or parts.fragment:
        raise ValueError("Only public HTTP(S) URLs are supported")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    if port not in {80, 443}:
        raise ValueError("Unsupported port")
    addresses = socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(entry[4][0]).is_global for entry in addresses):
        raise ValueError("Private or invalid destination")
    address = addresses[0][4][0]
    sock = socket.create_connection((address, port), timeout=8)
    try:
        sock.settimeout(8)
        if parts.scheme == "https":
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=parts.hostname)
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        host = parts.hostname if port in {80, 443} else f"{parts.hostname}:{port}"
        request = f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: RAG-Knowledge/1.0\r\nAccept: text/html\r\nAccept-Encoding: identity\r\nConnection: close\r\n\r\n"
        sock.sendall(request.encode("ascii"))
        response = http.client.HTTPResponse(sock)
        response.begin()
        if response.status != 200:
            raise ValueError(f"HTTP {response.status}; redirects are not followed")
        if "text/html" not in response.getheader("Content-Type", "").lower():
            raise ValueError("URL is not HTML")
        if int(response.getheader("Content-Length", "0")) > MAX_BYTES:
            raise ValueError("Response too large")
        data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("Response too large")
        return data
    finally:
        sock.close()
