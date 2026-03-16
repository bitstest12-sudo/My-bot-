# ⚡ Quotex Auto Trading Bot

> **⚠️ DISCLAIMER:** This tool is for educational purposes only.
> Automated binary options trading carries significant financial risk.
> Past performance is not indicative of future results.
> Never trade with money you cannot afford to lose.

---

## 📁 Project Structure

```
quotex_bot/
├── main.py           ← Entry point — run this
├── bot.py            ← Core Selenium automation & trade execution
├── strategies.py     ← 12 trading strategies + signal aggregator
├── risk_manager.py   ← Stop loss, profit target, cooldown logic
├── dashboard.py      ← Flask + Socket.IO web dashboard
├── config.py         ← All configurable settings
├── templates/
│   └── index.html    ← Dashboard UI
└── requirements.txt
```

---

## 🚀 Quick Setup

### 1. Install Python 3.10+
Download from [python.org](https://python.org)

### 2. Install dependencies
```bash
pip install -r requirements.txt
```

### 3. Install Google Chrome
The bot uses Chrome for automation.  
ChromeDriver is auto-installed by `webdriver-manager`.

### 4. Configure the bot
Edit **`config.py`** before running:

| Setting | Default | Description |
|---|---|---|
| `trade_amount` | `1` | USD per trade |
| `expiry_time` | `60` | Seconds (min 60) |
| `min_confidence` | `0.65` | 65% min agreement |
| `min_strategy_agreement` | `6` | At least 6/12 strategies |
| `stop_loss_limit` | `15` | Stop if down $15 |
| `daily_profit_target` | `30` | Pause if up $30 |
| `cooldown_seconds` | `30` | Wait between trades |
| `max_consecutive_losses` | `3` | Stop after 3 losses in a row |
| `headless` | `False` | `True` = invisible browser |

### 5. Run the bot
```bash
python main.py
```

### 6. Open the dashboard
Navigate to: **http://127.0.0.1:5000**

### 7. Log in to Quotex
A Chrome window will open automatically at Quotex.  
**Log in manually** — the bot detects login and starts monitoring.

---

## 📊 Strategies (12 total)

| # | Strategy | Signal Type |
|---|---|---|
| 1 | Trend Detection | EMA20 vs EMA50 direction |
| 2 | Support & Resistance | Price near key levels |
| 3 | RSI Momentum | Overbought/oversold + midline cross |
| 4 | MA Crossover | Golden/Death cross (EMA9 vs EMA21) |
| 5 | Candlestick Patterns | Doji, hammer, engulfing, soldiers, crows |
| 6 | Breakout Detection | Price breaking 20-candle high/low |
| 7 | Reversal Patterns | Double top/bottom, HH/LL exhaustion |
| 8 | Volatility Filter | ATR-based volatility squeeze/release |
| 9 | Bollinger Bands | Mean reversion at upper/lower bands |
| 10 | MACD | Line crossover + histogram momentum |
| 11 | Stochastic Oscillator | K/D crossover in overbought/oversold |
| 12 | Volume Analysis | Relative volume spike with direction |

**A trade is only placed when ≥ 6 strategies agree on the same direction.**

---

## 🛡 Risk Management

- **Stop Loss Limit** — Bot stops if total session loss exceeds limit
- **Daily Profit Target** — Bot pauses after hitting target (prevents greed)
- **Cooldown Period** — Mandatory wait between trades
- **Max Consecutive Losses** — Emergency stop after N losses in a row
- **Max Trades Per Session** — Hard cap on daily trade count
- **Optional Martingale** — Enable in `config.py` (use with caution)

---

## 🔧 Troubleshooting

**Bot can't find trade buttons:**
- Quotex updates its UI frequently. Update the CSS selectors in `bot.py`
- Check the `SEL_UP_BUTTON` and `SEL_DOWN_BUTTON` class attributes

**No candle data:**
- The bot uses WebSocket interception + DOM scraping
- Make sure you're on the trading page after login

**ChromeDriver error:**
```bash
pip install webdriver-manager --upgrade
```

**Port 5000 already in use:**
Change `dashboard_port` in `config.py`

---

## 📝 License
MIT License — use at your own risk.
