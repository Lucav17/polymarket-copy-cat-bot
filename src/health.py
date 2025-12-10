"""Health check HTTP server for Heroku and monitoring."""

import asyncio
import json
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler
from threading import Thread
from typing import Any, Callable, Optional

from src.logger import LoggerMixin


class HealthCheckHandler(BaseHTTPRequestHandler):
    """HTTP request handler for health checks."""

    # Class-level stats callback
    get_stats: Optional[Callable[[], dict[str, Any]]] = None
    start_time: datetime = datetime.utcnow()

    def do_GET(self) -> None:
        """Handle GET requests."""
        if self.path == "/health" or self.path == "/":
            self._send_health()
        elif self.path == "/stats":
            self._send_stats()
        else:
            self._send_not_found()

    def _send_health(self) -> None:
        """Send health check response."""
        uptime = (datetime.utcnow() - self.start_time).total_seconds()

        response = {
            "status": "healthy",
            "uptime_seconds": int(uptime),
            "timestamp": datetime.utcnow().isoformat(),
        }

        self._send_json(200, response)

    def _send_stats(self) -> None:
        """Send application statistics."""
        stats = {"status": "ok"}

        if self.get_stats:
            try:
                stats.update(self.get_stats())
            except Exception as e:
                stats["error"] = str(e)

        self._send_json(200, stats)

    def _send_not_found(self) -> None:
        """Send 404 response."""
        self._send_json(404, {"error": "Not found"})

    def _send_json(self, status: int, data: dict) -> None:
        """Send JSON response.

        Args:
            status: HTTP status code.
            data: Response data.
        """
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def log_message(self, format: str, *args) -> None:
        """Suppress default logging."""
        pass  # Don't log every request


class HealthServer(LoggerMixin):
    """HTTP server for health checks and monitoring."""

    def __init__(self, port: int = 8080):
        """Initialize the health server.

        Args:
            port: Port to listen on.
        """
        self.port = port
        self._server: Optional[HTTPServer] = None
        self._thread: Optional[Thread] = None

    def start(self, stats_callback: Optional[Callable[[], dict[str, Any]]] = None) -> None:
        """Start the health server in a background thread.

        Args:
            stats_callback: Optional callback to get application stats.
        """
        HealthCheckHandler.get_stats = stats_callback
        HealthCheckHandler.start_time = datetime.utcnow()

        self._server = HTTPServer(("0.0.0.0", self.port), HealthCheckHandler)

        self._thread = Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

        self.logger.info(
            "Health server started",
            port=self.port,
            endpoints=["/health", "/stats"],
        )

    def stop(self) -> None:
        """Stop the health server."""
        if self._server:
            self._server.shutdown()
            self._server = None

        if self._thread:
            self._thread.join(timeout=5)
            self._thread = None

        self.logger.info("Health server stopped")
