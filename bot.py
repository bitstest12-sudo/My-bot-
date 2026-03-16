"""
Quotex Auto Trading Bot - Core Engine
Handles browser automation, data extraction, and trade execution.
"""

import time
import json
import logging
import threading
from datetime import datetime
from collections import deque

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.action_chains import ActionChains
from selenium.common.exceptions import (
    TimeoutException, NoSuchElementException, WebDriverException
)

from config import CONFIG, STRATEGY_WEIGHTS
from strategies import Candle, SignalAggregator
from risk_manager import RiskManager

logger = logging.getLogger(__name__)


class QuotexBot:
    """Main bot class — connects to Quotex and manages the full trade lifecycle."""

    # ── Quotex DOM selectors (update if site changes) ──────────────────────
    SEL_AMOUNT_INPUT  = "input.input-control__input[class*='amount']"
    SEL_UP_BUTTON     = ".call-button, .btn-call, [class*='call']"
    SEL_DOWN_BUTTON   = ".put-button, .btn-put, [class*='put']"
    SEL_PRICE_CURRENT = ".chart-price, [class*='current-price'], .asset-price"
    SEL_PAIR_NAME     = ".asset-select__title, [class*='asset-name']"
    SEL_EXPIRY_SELECT = ".duration-control, [class*='expiry'], [class*='duration']"

    def __init__(self):
        self.config      = CONFIG
        self.aggregator  = SignalAggregator(STRATEGY_WEIGHTS)
        self.risk        = RiskManager(CONFIG)
        self.driver      = None
        self.candles     = deque(maxlen=CONFIG["candle_history"])
        self.running     = False
        self.status      = "idle"
        self.last_signal = {}
        self.ws_prices   = deque(maxlen=500)   # raw WS price ticks
        self._open_trades= {}                  # id → expiry_time
        self._lock       = threading.Lock()

    # ─────────────────────────────────────────────────────────────────────
    # Browser & Login
    # ─────────────────────────────────────────────────────────────────────
    def _build_driver(self) -> webdriver.Chrome:
        opts = Options()
        if self.config["headless"]:
            opts.add_argument("--headless=new")
        opts.add_argument("--no-sandbox")
        opts.add_argument("--disable-dev-shm-usage")
        opts.add_argument("--disable-blink-features=AutomationControlled")
        opts.add_experimental_option("excludeSwitches", ["enable-automation"])
        opts.add_experimental_option("useAutomationExtension", False)
        opts.add_argument("--window-size=1400,900")
        opts.add_argument(
            "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        )
        # Enable CDP for WebSocket interception
        opts.set_capability("goog:loggingPrefs", {"performance": "ALL"})

        try:
            driver = webdriver.Chrome(options=opts)
        except Exception:
            # Fallback: try with webdriver-manager
            from webdriver_manager.chrome import ChromeDriverManager
            service = Service(ChromeDriverManager().install())
            driver = webdriver.Chrome(service=service, options=opts)

        driver.execute_cdp_cmd(
            "Page.addScriptToEvaluateOnNewDocument",
            {"source": "Object.defineProperty(navigator, 'webdriver', {get:()=>undefined})"},
        )
        return driver

    def connect(self) -> bool:
        """Open browser and navigate to Quotex."""
        logger.info("Opening browser and connecting to Quotex…")
        try:
            self.driver = self._build_driver()
            self.driver.get(self.config["quotex_url"])
            self.status = "waiting_login"
            logger.info("Browser opened. Please log in at: %s", self.config["quotex_url"])
            return True
        except Exception as e:
            logger.error("Failed to open browser: %s", e)
            self.status = "error"
            return False

    def wait_for_login(self, timeout: int = 120) -> bool:
        """
        Wait until the user has logged in by checking for trading UI elements.
        The user must log in manually in the opened browser window.
        """
        logger.info("Waiting for login (timeout=%ds)…", timeout)
        start = time.time()
        trading_indicators = [
            "/en/trade", "/trade", "quotex.io/en/trade", "platform"
        ]
        while time.time() - start < timeout:
            url = self.driver.current_url.lower()
            if any(p in url for p in trading_indicators):
                logger.info("Login detected. URL: %s", url)
                self.status = "logged_in"
                time.sleep(3)  # Let page settle
                return True
            time.sleep(2)
        logger.error("Login timeout after %ds", timeout)
        self.status = "error"
        return False

    # ─────────────────────────────────────────────────────────────────────
    # Market Data Extraction
    # ─────────────────────────────────────────────────────────────────────
    def _intercept_ws_prices(self):
        """Extract real-time price data from WebSocket performance logs."""
        try:
            logs = self.driver.get_log("performance")
            for entry in logs:
                msg = json.loads(entry["message"])["message"]
                if msg.get("method") == "Network.webSocketFrameReceived":
                    payload = msg.get("params", {}).get("response", {}).get("payloadData", "")
                    if payload:
                        self._parse_ws_payload(payload)
        except Exception:
            pass  # Silently ignore log parse errors

    def _parse_ws_payload(self, payload: str):
        """Parse Quotex WebSocket payload for candle/price data."""
        try:
            data = json.loads(payload)
            # Quotex sends candle data in various formats
            if isinstance(data, dict):
                # Format 1: {"asset": "EURUSD", "candle": {...}}
                if "candle" in data:
                    c = data["candle"]
                    self._push_candle(c)
                # Format 2: {"price": 1.0852, "time": 1234567890}
                elif "price" in data:
                    self.ws_prices.append({
                        "price": float(data["price"]),
                        "time": data.get("time", time.time()),
                    })
            elif isinstance(data, list) and len(data) >= 5:
                # Format 3: [time, open, close, high, low]
                self._push_candle({
                    "time": data[0], "open": data[1],
                    "close": data[2], "high": data[3], "low": data[4],
                })
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            pass

    def _push_candle(self, raw: dict):
        """Convert raw dict to Candle namedtuple and append to buffer."""
        try:
            candle = Candle(
                open=float(raw.get("open", raw.get("o", 0))),
                high=float(raw.get("high", raw.get("h", 0))),
                low=float(raw.get("low", raw.get("l", 0))),
                close=float(raw.get("close", raw.get("c", 0))),
                volume=float(raw.get("volume", raw.get("v", 1))),
                timestamp=raw.get("time", raw.get("t", time.time())),
            )
            if candle.high >= candle.low > 0 and candle.close > 0:
                with self._lock:
                    self.candles.append(candle)
        except Exception:
            pass

    def get_current_price(self) -> float:
        """Scrape current price from DOM as fallback."""
        selectors = [
            ".chart-price__value",
            "[class*='current-price']",
            "[class*='price-value']",
            ".asset-price__value",
        ]
        for sel in selectors:
            try:
                el = self.driver.find_element(By.CSS_SELECTOR, sel)
                text = el.text.strip().replace(",", "")
                price = float("".join(c for c in text if c.isdigit() or c == "."))
                if price > 0:
                    return price
            except Exception:
                continue
        # Fallback: last known WS price
        if self.ws_prices:
            return self.ws_prices[-1]["price"]
        return 0.0

    def get_active_pair(self) -> str:
        """Get the currently selected trading asset."""
        selectors = [
            ".asset-select__title",
            "[class*='asset-name']",
            "[class*='pair-name']",
            ".trading-asset__name",
        ]
        for sel in selectors:
            try:
                el = self.driver.find_element(By.CSS_SELECTOR, sel)
                return el.text.strip()
            except Exception:
                continue
        return "UNKNOWN"

    def _build_synthetic_candles(self):
        """Build OHLCV candles from raw price ticks if WS candles aren't available."""
        prices = list(self.ws_prices)
        if len(prices) < 2:
            return
        # Group into 60-second buckets
        buckets: dict[int, list] = {}
        for p in prices:
            bucket = int(p["time"]) // 60 * 60
            buckets.setdefault(bucket, []).append(p["price"])

        with self._lock:
            for ts in sorted(buckets.keys()):
                ps = buckets[ts]
                candle = Candle(
                    open=ps[0], close=ps[-1],
                    high=max(ps), low=min(ps),
                    volume=len(ps), timestamp=ts,
                )
                if not any(c.timestamp == ts for c in self.candles):
                    self.candles.append(candle)

    # ─────────────────────────────────────────────────────────────────────
    # Trade Execution
    # ─────────────────────────────────────────────────────────────────────
    def _set_trade_amount(self, amount: float):
        """Set trade amount in the Quotex UI."""
        selectors = [
            "input[data-id='amount']",
            ".input-control__input",
            "input[name='amount']",
            "[class*='amount'] input",
        ]
        for sel in selectors:
            try:
                el = WebDriverWait(self.driver, 3).until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, sel))
                )
                el.clear()
                el.send_keys(str(amount))
                logger.debug("Amount set to %s", amount)
                return True
            except Exception:
                continue
        logger.warning("Could not set trade amount")
        return False

    def _set_expiry(self, seconds: int):
        """Set expiry time. Quotex typically uses 60s minimum."""
        # Try clicking expiry selector and choosing the value
        try:
            selectors = [
                "[class*='duration']",
                "[class*='expiry']",
                ".time-picker",
            ]
            for sel in selectors:
                try:
                    el = self.driver.find_element(By.CSS_SELECTOR, sel)
                    el.click()
                    time.sleep(0.5)
                    # Try to find the option matching our expiry
                    options = self.driver.find_elements(
                        By.CSS_SELECTOR,
                        f"[data-value='{seconds}'], [class*='option']"
                    )
                    for opt in options:
                        if str(seconds // 60) in opt.text or str(seconds) in opt.text:
                            opt.click()
                            return True
                except Exception:
                    continue
        except Exception:
            pass
        return False

    def _click_direction(self, direction: int) -> bool:
        """Click the UP or DOWN trade button."""
        if direction == 1:
            selectors = [
                ".call-button", ".btn--call", "[data-type='call']",
                "[class*='call']", ".up-button", "[class*='up-btn']",
            ]
        else:
            selectors = [
                ".put-button", ".btn--put", "[data-type='put']",
                "[class*='put']", ".down-button", "[class*='down-btn']",
            ]

        for sel in selectors:
            try:
                btn = WebDriverWait(self.driver, 3).until(
                    EC.element_to_be_clickable((By.CSS_SELECTOR, sel))
                )
                btn.click()
                logger.info("Clicked %s button", "UP" if direction == 1 else "DOWN")
                return True
            except Exception:
                continue

        # JavaScript fallback
        try:
            js = """
                var buttons = document.querySelectorAll('button');
                for(var b of buttons) {
                    if(b.textContent.toLowerCase().includes('%s')) {
                        b.click(); return true;
                    }
                }
                return false;
            """ % ("call" if direction == 1 else "put")
            return self.driver.execute_script(js)
        except Exception:
            pass

        logger.error("Could not click direction button")
        return False

    def execute_trade(self, direction: int, confidence: float, reason: str) -> bool:
        """Full trade execution flow."""
        pair = self.get_active_pair()
        amount = self.risk.get_trade_amount()
        expiry = self.config["expiry_time"]

        logger.info(
            "Executing trade → %s | Pair: %s | Amount: $%s | Confidence: %.1f%%",
            "UP" if direction == 1 else "DOWN", pair, amount, confidence * 100
        )

        try:
            self._set_trade_amount(amount)
            time.sleep(0.3)
            self._set_expiry(expiry)
            time.sleep(0.3)
            success = self._click_direction(direction)

            if success:
                trade_id = self.risk.record_trade_open(
                    direction, amount, pair, expiry, confidence
                )
                self._open_trades[trade_id] = time.time() + expiry
                logger.info("Trade #%d placed successfully", trade_id)
                # Schedule result check
                t = threading.Timer(
                    expiry + 2,
                    self._check_trade_result,
                    args=[trade_id, direction]
                )
                t.daemon = True
                t.start()
                return True
            return False

        except Exception as e:
            logger.error("Trade execution error: %s", e)
            return False

    def _check_trade_result(self, trade_id: int, direction: int):
        """
        Attempt to detect trade outcome. Quotex shows WIN/LOSS visually.
        We compare price movement as a heuristic when DOM scraping fails.
        """
        try:
            # Try DOM detection first
            result_selectors = [
                ".trade-result", "[class*='deal-result']",
                ".result-popup", "[class*='win']", "[class*='loss']",
            ]
            for sel in result_selectors:
                try:
                    el = self.driver.find_element(By.CSS_SELECTOR, sel)
                    text = el.text.lower()
                    won = "win" in text or "profit" in text
                    self.risk.record_trade_close(trade_id, won)
                    logger.info("Trade #%d result: %s", trade_id,
                                "WIN" if won else "LOSS")
                    return
                except Exception:
                    continue

            # Fallback: price direction heuristic
            with self._lock:
                if len(self.candles) >= 2:
                    price_now = self.candles[-1].close
                    price_open = self.candles[-2].close
                    price_moved_up = price_now > price_open
                    won = (direction == 1 and price_moved_up) or \
                          (direction == -1 and not price_moved_up)
                    self.risk.record_trade_close(trade_id, won)
                    logger.info("Trade #%d heuristic result: %s", trade_id,
                                "WIN" if won else "LOSS")
        except Exception as e:
            logger.error("Error checking trade result: %s", e)
        finally:
            self._open_trades.pop(trade_id, None)

    # ─────────────────────────────────────────────────────────────────────
    # Main Loop
    # ─────────────────────────────────────────────────────────────────────
    def _data_collection_loop(self):
        """Continuously collect price data from WS logs and DOM."""
        logger.info("Data collection loop started")
        while self.running:
            try:
                self._intercept_ws_prices()
                self._build_synthetic_candles()
                # DOM price as tick if WS fails
                price = self.get_current_price()
                if price > 0:
                    self.ws_prices.append({"price": price, "time": time.time()})
            except Exception as e:
                logger.debug("Data loop error: %s", e)
            time.sleep(1)

    def _signal_loop(self):
        """Continuously evaluate strategies and execute trades."""
        logger.info("Signal loop started")
        while self.running:
            try:
                with self._lock:
                    candles = list(self.candles)

                if len(candles) < 30:
                    logger.debug("Collecting candle data… (%d/30)", len(candles))
                    time.sleep(self.config["signal_interval"])
                    continue

                result = self.aggregator.aggregate(
                    candles,
                    min_agreement=self.config["min_strategy_agreement"]
                )
                self.last_signal = {
                    **result,
                    "pair": self.get_active_pair(),
                    "price": self.get_current_price(),
                    "timestamp": datetime.now().strftime("%H:%M:%S"),
                }

                direction = result["direction"]
                confidence = result["confidence"]

                if (direction != 0
                        and confidence >= self.config["min_confidence"]):
                    allowed, msg = self.risk.can_trade()
                    if allowed:
                        self.execute_trade(direction, confidence, result["reason"])
                    else:
                        logger.info("Trade blocked: %s", msg)

            except Exception as e:
                logger.error("Signal loop error: %s", e)

            time.sleep(self.config["signal_interval"])

    def start(self):
        """Full bot startup sequence."""
        logger.info("=" * 60)
        logger.info("  Quotex Auto Trading Bot — Starting")
        logger.info("=" * 60)

        if not self.connect():
            return

        if not self.wait_for_login(timeout=180):
            logger.error("Could not detect login. Exiting.")
            self.stop()
            return

        self.running = True
        self.status = "running"
        logger.info("Bot is now RUNNING")

        # Start data collection thread
        data_thread = threading.Thread(target=self._data_collection_loop, daemon=True)
        data_thread.start()

        # Start signal/trade thread
        signal_thread = threading.Thread(target=self._signal_loop, daemon=True)
        signal_thread.start()

        # Keep main thread alive
        try:
            while self.running:
                time.sleep(1)
        except KeyboardInterrupt:
            logger.info("KeyboardInterrupt — stopping bot")
            self.stop()

    def stop(self):
        """Gracefully shut down the bot."""
        logger.info("Stopping bot…")
        self.running = False
        self.status = "stopped"
        if self.driver:
            try:
                self.driver.quit()
            except Exception:
                pass
        logger.info("Bot stopped. Final stats: %s", self.risk.get_stats())

    def get_state(self) -> dict:
        """Return full bot state for the dashboard."""
        with self._lock:
            candle_list = list(self.candles)
        latest_candle = None
        if candle_list:
            c = candle_list[-1]
            latest_candle = {
                "open": c.open, "high": c.high,
                "low": c.low, "close": c.close,
                "volume": c.volume,
                "timestamp": c.timestamp,
            }
        return {
            "status": self.status,
            "running": self.running,
            "pair": self.get_active_pair() if self.driver else "N/A",
            "candle_count": len(candle_list),
            "latest_candle": latest_candle,
            "last_signal": self.last_signal,
            "stats": self.risk.get_stats(),
            "trade_history": self.risk.trade_history[-20:],  # Last 20 trades
            "open_trades": len(self._open_trades),
        }
