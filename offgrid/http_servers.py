"""HTTP server base classes for OffGrid's local web services.

``http.server.HTTPServer.server_bind`` asks the operating system for the host
name of the bound address by calling ``socket.getfqdn``. On macOS 15 and newer
that reverse lookup can stall for about 35 seconds before the server starts
listening. OffGrid's servers report the numeric bind address and never use the
looked-up name, so they skip that lookup.
"""

from __future__ import annotations

import socketserver
from http.server import ThreadingHTTPServer


class OffGridHTTPServer(ThreadingHTTPServer):
    """Threaded HTTP server that binds without a reverse DNS lookup."""

    def server_bind(self) -> None:
        # Skip HTTPServer.server_bind, which calls socket.getfqdn(host).
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = int(port)
