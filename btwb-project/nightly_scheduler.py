"""
Entry point for the Render Cron Job. Runs every ~10 minutes; only does
anything during the nightly trigger window (19:55-20:15 America/New_York),
which is checked with a timezone-aware clock so it stays correct across
DST changes without ever needing the cron schedule itself edited.
"""
import logging
import os
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

APP_BASE_URL = os.environ.get("APP_BASE_URL", "https://btwb-project-1.onrender.com")
TIMEZONE = ZoneInfo("America/New_York")

# Render can answer 429 (or 502/503) for a sleeping free-tier service instead
# of holding the request while it wakes. Those replies don't come from the app,
# so asking again is safe. Eight tries a minute apart keeps the run short of
# the next 10-minute tick.
RETRY_STATUSES = {429, 502, 503}
MAX_ATTEMPTS = 8
RETRY_DELAY_SECONDS = 60


def in_trigger_window(now_local):
    # The Cron Job itself fires every 10 minutes (*/10 * * * *, aligned to
    # :00/:10/:20/...), so this window must stay under 10 minutes wide --
    # otherwise two separate ticks (e.g. 20:00 and 20:10) both land inside
    # it, each one independently calling /prepare_post and sending its own
    # duplicate email. 10 minutes centered on the intended 20:00 trigger
    # leaves margin on both sides for any scheduling jitter while still
    # only ever catching the one tick.
    window_start = now_local.replace(hour=19, minute=55, second=0, microsecond=0)
    window_end = window_start + timedelta(minutes=10)
    return window_start <= now_local < window_end


def request_poster(date_str):
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            # Render's free tier can take 30-50s to wake from idle; give it room.
            response = requests.get(f"{APP_BASE_URL}/prepare_post", params={"date": date_str}, timeout=120)
        except requests.exceptions.ConnectionError as error:
            if attempt == MAX_ATTEMPTS:
                raise
            problem = str(error)
        else:
            if response.status_code not in RETRY_STATUSES or attempt == MAX_ATTEMPTS:
                response.raise_for_status()
                return response
            problem = f"HTTP {response.status_code}"

        logger.warning(
            "Attempt %d/%d failed (%s), retrying in %ds", attempt, MAX_ATTEMPTS, problem, RETRY_DELAY_SECONDS
        )
        time.sleep(RETRY_DELAY_SECONDS)


def main():
    now_local = datetime.now(TIMEZONE)
    logger.info("Nightly check running at %s (America/New_York)", now_local.isoformat())

    if not in_trigger_window(now_local):
        logger.info("Outside the 19:55-20:15 ET trigger window, nothing to do.")
        return

    tomorrow = (now_local + timedelta(days=1)).strftime("%Y-%m-%d")
    logger.info("Within trigger window, requesting poster for %s", tomorrow)

    response = request_poster(tomorrow)
    logger.info("Poster prepared and approval email sent for %s: %s", tomorrow, response.json())


if __name__ == "__main__":
    main()
