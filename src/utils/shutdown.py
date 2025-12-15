"""
Graceful shutdown handler for the scraper.

Handles SIGTERM and SIGINT signals to allow clean resource cleanup.
"""

import logging
import signal


logger = logging.getLogger(__name__)


class GracefulShutdown:
    """
    Handle graceful shutdown on SIGTERM/SIGINT.

    Allows cleanup of resources before exit.
    """

    def __init__(self):
        """Initialize the graceful shutdown handler."""
        self.shutdown_requested = False
        signal.signal(signal.SIGTERM, self._signal_handler)
        signal.signal(signal.SIGINT, self._signal_handler)

    def _signal_handler(self, signum, frame):
        """Handle shutdown signals."""
        signal_name = "SIGTERM" if signum == signal.SIGTERM else "SIGINT"
        logger.info(f"Received {signal_name}, initiating graceful shutdown...")
        self.shutdown_requested = True

    def is_shutdown_requested(self) -> bool:
        """Check if shutdown was requested."""
        return self.shutdown_requested
