import os
import sys
import threading

from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "core"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        # Start the cron jobs with the web process, as the legacy project did. Not for tests,
        # migrations or management commands.
        if "runserver" in sys.argv or "gunicorn" in sys.argv or "uvicorn" in sys.argv:
            if os.environ.get("RUN_MAIN") == "true" or "runserver" not in sys.argv:
                from . import scheduler
                # Wait briefly so Django finishes starting before any database work runs.
                timer = threading.Timer(2.0, scheduler.start)
                timer.daemon = True
                timer.start()
