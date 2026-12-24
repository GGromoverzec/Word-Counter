"""Only fixed event codes may reach the rotating file."""
import logging
from logging.handlers import RotatingFileHandler


class OptionalLog(RotatingFileHandler):
    def handleError(self, record):
        # A read-only portable directory must not interrupt the counter.
        self.disabled = True

    disabled = False


class Diagnostics:
    def __init__(self, directory):
        self.logger = logging.Logger("wordcounter", logging.INFO)
        self.handler = OptionalLog(directory / "wordcounter.log", maxBytes=65536,
                                           backupCount=2, encoding="utf8", delay=True)
        self.handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        self.logger.addHandler(self.handler)

    def record(self, code, enabled):
        if enabled and not self.handler.disabled and code in ("started", "stopped", "recovered", "blocked",
                                "save_failed", "session_error", "device_missing"):
            self.logger.info(code)

    def close(self):
        self.handler.close()
