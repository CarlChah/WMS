"""Settings, read from the environment."""
from __future__ import annotations

import os
from datetime import datetime

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./wms.db")
SEED = int(os.environ.get("WMS_SEED", "7"))
# The sample warehouse's first morning, in site time. A Monday, the same one the TMS sample starts on.
SIM_START = datetime.fromisoformat(os.environ.get("WMS_SIM_START", "2027-01-11T06:00:00"))
AUTOSTART = os.environ.get("WMS_AUTOSTART", "1") == "1"


def _origin(o: str) -> str:
    o = o.strip().rstrip("/")
    return o if o == "*" or "://" in o else "https://" + o  # a bare host name, as a hosting service hands it over


# Which web addresses may call the API from a browser. "*" (any) suits a laptop; online it is the web app's address.
CORS_ORIGINS = [_origin(o) for o in os.environ.get("WMS_CORS", "*").split(",") if o.strip()]
DEMO_COMPANY = "Bayline Supply"
# Accounts and hosting
THROTTLE = os.environ.get("WMS_THROTTLE", "1") == "1"  # slow down password guessing; tests turn it off
MAX_GUESTS = int(os.environ.get("WMS_MAX_GUESTS", "100"))
GUEST_IDLE_HOURS = float(os.environ.get("WMS_GUEST_IDLE_HOURS", "24"))
IDLE_PAUSE_SECONDS = float(os.environ.get("WMS_IDLE_PAUSE_SECONDS", "120"))  # a company's clock waits when nobody has it open
BACKGROUND_CLOCK = os.environ.get("WMS_BACKGROUND_CLOCK", "1") == "1"
PLAN_SECONDS = float(os.environ.get("WMS_PLAN_SECONDS", "0.8"))  # computing time for a re-plan somebody is waiting for
AUTO_PLAN_SECONDS = float(os.environ.get("WMS_AUTO_PLAN_SECONDS", "0.12"))  # and for the ones the clock starts by itself
KEEP_DAYS = int(os.environ.get("WMS_KEEP_DAYS", "14"))  # finished work older than this is cleared from the live tables
KEEP_LIVE_DAYS = int(os.environ.get("WMS_KEEP_LIVE_DAYS", "800"))  # orders and stock movements of a warehouse that runs for real: a recall can come late
