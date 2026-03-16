"""
Quotex Auto Trading Bot — Entry Point
Run: python main.py
Dashboard: http://127.0.0.1:5000
"""

import logging
import threading
import sys
import os

# ── Logging setup ─────────────────────────────────────────────────
from config import CONFIG

logging.basicConfig(
    level=getattr(logging, CONFIG["log_level"], logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(CONFIG["log_file"], encoding="utf-8"),
    ],
)
logger = logging.getLogger("main")


def main():
    logger.info("=" * 60)
    logger.info("  Quotex Auto Trading Bot")
    logger.info("  Dashboard: http://%s:%d",
                CONFIG["dashboard_host"], CONFIG["dashboard_port"])
    logger.info("=" * 60)

    from bot import QuotexBot
    from dashboard import start_dashboard

    bot = QuotexBot()

    # Start dashboard in background thread
    dash_thread = threading.Thread(
        target=start_dashboard,
        kwargs={
            "bot_instance": bot,
            "host": CONFIG["dashboard_host"],
            "port": CONFIG["dashboard_port"],
            "debug": CONFIG["dashboard_debug"],
        },
        daemon=True,
    )
    dash_thread.start()
    logger.info("Dashboard thread started")

    # Start the bot (blocking — runs until KeyboardInterrupt)
    try:
        bot.start()
    except KeyboardInterrupt:
        logger.info("Shutdown requested by user")
        bot.stop()
    except Exception as e:
        logger.exception("Fatal error: %s", e)
        bot.stop()
        sys.exit(1)


if __name__ == "__main__":
    main()
