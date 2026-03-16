"""
Quotex Auto Trading Bot - Web Dashboard
Real-time dashboard powered by Flask + Socket.IO
"""

import logging
import threading
import time
from flask import Flask, render_template, jsonify, request
from flask_socketio import SocketIO, emit

logger = logging.getLogger(__name__)

app = Flask(__name__)
app.config["SECRET_KEY"] = "quotex_bot_secret_2024"
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

# Global bot reference (set in main.py)
_bot = None


def set_bot(bot_instance):
    global _bot
    _bot = bot_instance


# ─────────────────────────────────────────────────────────────────────────────
# Routes
# ─────────────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/state")
def api_state():
    if _bot is None:
        return jsonify({"error": "Bot not initialized"}), 503
    return jsonify(_bot.get_state())


@app.route("/api/start", methods=["POST"])
def api_start():
    if _bot is None:
        return jsonify({"error": "Bot not initialized"}), 503
    if not _bot.running:
        t = threading.Thread(target=_bot.start, daemon=True)
        t.start()
        return jsonify({"status": "starting"})
    return jsonify({"status": "already_running"})


@app.route("/api/stop", methods=["POST"])
def api_stop():
    if _bot is None:
        return jsonify({"error": "Bot not initialized"}), 503
    _bot.stop()
    return jsonify({"status": "stopped"})


@app.route("/api/config", methods=["GET"])
def api_config():
    from config import CONFIG
    # Return safe subset (no credentials)
    safe_keys = [
        "trade_amount", "expiry_time", "min_confidence",
        "min_strategy_agreement", "max_trades_per_session",
        "stop_loss_limit", "daily_profit_target", "cooldown_seconds",
        "max_consecutive_losses", "martingale_enabled",
    ]
    return jsonify({k: CONFIG[k] for k in safe_keys})


@app.route("/api/config", methods=["POST"])
def api_update_config():
    from config import CONFIG
    data = request.json or {}
    numeric_keys = [
        "trade_amount", "expiry_time", "min_confidence",
        "min_strategy_agreement", "max_trades_per_session",
        "stop_loss_limit", "daily_profit_target", "cooldown_seconds",
        "max_consecutive_losses",
    ]
    for k in numeric_keys:
        if k in data:
            try:
                CONFIG[k] = float(data[k])
            except (ValueError, TypeError):
                pass
    if "martingale_enabled" in data:
        CONFIG["martingale_enabled"] = bool(data["martingale_enabled"])
    if _bot:
        _bot.risk.config = CONFIG
    return jsonify({"status": "updated"})


# ─────────────────────────────────────────────────────────────────────────────
# WebSocket — Push state to dashboard every 2 seconds
# ─────────────────────────────────────────────────────────────────────────────

@socketio.on("connect")
def handle_connect():
    logger.debug("Dashboard client connected")
    emit("connected", {"message": "Connected to Quotex Bot"})


def _push_state_loop():
    """Background thread that pushes bot state to all connected clients."""
    while True:
        try:
            if _bot is not None:
                state = _bot.get_state()
                socketio.emit("state_update", state)
        except Exception as e:
            logger.debug("Push error: %s", e)
        time.sleep(2)


def start_dashboard(bot_instance, host="127.0.0.1", port=5000, debug=False):
    """Start the dashboard. Call this from main.py."""
    set_bot(bot_instance)
    push_thread = threading.Thread(target=_push_state_loop, daemon=True)
    push_thread.start()
    logger.info("Dashboard running at http://%s:%d", host, port)
    socketio.run(app, host=host, port=port, debug=debug, use_reloader=False)
