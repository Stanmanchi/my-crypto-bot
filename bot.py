import os
import time
import threading
import ccxt
import pandas as pd
import telebot
from flask import Flask

# --- AUTO-CLEAN ENVIRONMENT VARIABLES ---
BOT_TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
BINANCE_KEY = os.environ.get("BINANCE_API_KEY", "").strip()
BINANCE_SECRET = os.environ.get("BINANCE_API_SECRET", "").strip()

app = Flask(__name__)

# --- BOT MEMORY & DEFAULT SETTINGS ---
state = {
    "running": False,
    "chat_id": None,
    "symbol": "BTC/USDT",
    "amount": 100.0,
    "profit_target": 15.0,
    "max_loss": 10.0,
    "session_pnl": 0.0,
    "in_position": False,
    "side": None,
    "entry_price": 0.0,
}

bot = telebot.TeleBot(BOT_TOKEN) if BOT_TOKEN else None

def get_exchange():
    if BINANCE_KEY and BINANCE_SECRET:
        ex = ccxt.binance({
            "apiKey": BINANCE_KEY,
            "secret": BINANCE_SECRET,
            "enableRateLimit": True,
        })
        ex.set_sandbox_mode(True)
        return ex
    return ccxt.kraken({"enableRateLimit": True})

def get_indicators(exchange, pair):
    bars = exchange.fetch_ohlcv(pair, timeframe="5m", limit=210)
    df = pd.DataFrame(bars, columns=["time", "open", "high", "low", "close", "volume"])
    df["ema200"] = df["close"].ewm(span=200, adjust=False).mean()
    
    delta = df["close"].diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
    rs = gain / loss
    df["rsi"] = 100 - (100 / (1 + rs))
    
    latest = df.iloc[-1]
    prev = df.iloc[-2]
    return latest["close"], latest["ema200"], latest["rsi"], prev["rsi"]

def send_msg(text):
    if bot and state["chat_id"]:
        try:
            bot.send_message(state["chat_id"], text, parse_mode="Markdown")
        except Exception as e:
            print("Telegram send error:", e)

def trading_loop():
    while True:
        if state["running"]:
            try:
                ex = get_exchange()
                price, ema200, rsi, prev_rsi = get_indicators(ex, state["symbol"])
                mode_label = "Binance Demo" if (BINANCE_KEY and BINANCE_SECRET) else "Simulation"

                if state["in_position"]:
                    pct = (price - state["entry_price"]) / state["entry_price"]
                    pnl = state["amount"] * pct

                    if pct >= 0.02 or pct <= -0.01:
                        if mode_label == "Binance Demo":
                            qty = round(state["amount"] / state["entry_price"], 5)
                            ex.create_market_sell_order(state["symbol"], qty)

                        state["session_pnl"] += pnl
                        state["in_position"] = False
                        reason = "✅ Take-Profit" if pct >= 0.02 else "🔻 Stop-Loss"
                        send_msg(
                            f"{reason} Hit on *{state['symbol']}*\n"
                            f"Exit Price: `${price:,.2f}`\n"
                            f"Trade PnL: `${pnl:+.2f}`\n"
                            f"Total Session Profit: `${state['session_pnl']:+.2f}`"
                        )

                elif not state["in_position"]:
                    if price > ema200 and prev_rsi < 38 and rsi >= 38:
                        if mode_label == "Binance Demo":
                            qty = round(state["amount"] / price, 5)
                            ex.create_market_buy_order(state["symbol"], qty)

                        state["in_position"] = True
                        state["side"] = "LONG"
                        state["entry_price"] = price
                        send_msg(
                            f"🚀 *BUY OPENED* ({mode_label})\n"
                            f"Pair: `{state['symbol']}`\n"
                            f"Entry: `${price:,.2f}` | Amount: `${state['amount']}`\n"
                            f"RSI: `{rsi:.1f}` | 200 EMA: `${ema200:,.2f}`"
                        )

                if state["session_pnl"] >= state["profit_target"]:
                    state["running"] = False
                    send_msg(
                        f"🎉 *PROFIT TARGET REACHED!*\n"
                        f"Final Profit: `${state['session_pnl']:+.2f}`\n"
                        f"Bot has stopped automatically."
                    )
                elif state["session_pnl"] <= -state["max_loss"]:
                    state["running"] = False
                    send_msg(
                        f"🛑 *MAX LOSS LIMIT HIT*\n"
                        f"Session PnL: `${state['session_pnl']:+.2f}`\n"
                        f"Bot stopped automatically to protect capital."
                    )

            except Exception as e:
                print("Trading loop error:", e)

        time.sleep(15)

if bot:
    @bot.message_handler(commands=["start", "help"])
    def cmd_help(message):
        state["chat_id"] = message.chat.id
        bot.reply_to(
            message,
            "🤖 *24/7 Crypto Trading Bot Ready!*\n\n"
            "*Commands:*\n"
            "▶️ `/run 100 15 10` — Trade $100, stop at +$15 profit or -$10 loss\n"
            "🪙 `/pair ETH/USDT` — Change coin pair\n"
            "📊 `/status` — View live price, RSI, and session profit\n"
            "⏹️ `/stop` — Stop the bot immediately\n"
            "🔄 `/reset` — Reset session profit to $0.00",
            parse_mode="Markdown",
        )

    @bot.message_handler(commands=["run"])
    def cmd_run(message):
        state["chat_id"] = message.chat.id
        parts = message.text.split()
        if len(parts) >= 4:
            try:
                state["amount"] = float(parts[1])
                state["profit_target"] = float(parts[2])
                state["max_loss"] = float(parts[3])
            except ValueError:
                bot.reply_to(message, "⚠️ Use numbers like: `/run 100 15 10`", parse_mode="Markdown")
                return

        state["running"] = True
        mode_label = "Binance Demo" if (BINANCE_KEY and BINANCE_SECRET) else "Simulation Mode"
        bot.reply_to(
            message,
            f"🟢 *Bot Started 24/7!* ({mode_label})\n"
            f"Pair: `{state['symbol']}`\n"
            f"Trade Amount: `${state['amount']}`\n"
            f"Profit Target: `+${state['profit_target']}`\n"
            f"Max Loss: `-${state['max_loss']}`\n\n"
            f"You can lock your phone now. I will message you on every trade!",
            parse_mode="Markdown",
        )

    @bot.message_handler(commands=["stop"])
    def cmd_stop(message):
        state["running"] = False
        bot.reply_to(message, "🔴 *Bot Stopped.*", parse_mode="Markdown")

    @bot.message_handler(commands=["reset"])
    def cmd_reset(message):
        state["running"] = False
        state["session_pnl"] = 0.0
        state["in_position"] = False
        bot.reply_to(message, "🔄 *Session Reset to $0.00.*", parse_mode="Markdown")

    @bot.message_handler(commands=["pair"])
    def cmd_pair(message):
        parts = message.text.split()
        if len(parts) == 2:
            state["symbol"] = parts[1].upper()
            bot.reply_to(message, f"✅ Coin pair set to `{state['symbol']}`", parse_mode="Markdown")
        else:
            bot.reply_to(message, "⚠️ Example: `/pair ETH/USDT`", parse_mode="Markdown")

    @bot.message_handler(commands=["status"])
    def cmd_status(message):
        state["chat_id"] = message.chat.id
        try:
            ex = get_exchange()
            price, ema200, rsi, _ = get_indicators(ex, state["symbol"])
            status_icon = "🟢 RUNNING" if state["running"] else "🔴 STOPPED"
            bot.reply_to(
                message,
                f"📊 *Bot Status:* {status_icon}\n"
                f"Pair: `{state['symbol']}` (`${price:,.2f}`)\n"
                f"200 EMA: `${ema200:,.2f}` | RSI: `{rsi:.1f}`\n"
                f"Open Trade: `{'YES' if state['in_position'] else 'NONE'}`\n"
                f"Session Profit: `${state['session_pnl']:+.2f}` (Target: `+${state['profit_target']}`)",
                parse_mode="Markdown",
            )
        except Exception as e:
            bot.reply_to(message, f"Error checking market: {e}")

def run_telegram():
    if not bot:
        print("ERROR: TELEGRAM_TOKEN is missing!")
        return
    while True:
        try:
            print("Starting Telegram bot polling...")
            bot.infinity_polling(timeout=30, long_polling_timeout=30)
        except Exception as e:
            print("Telegram polling error, retrying in 5s:", e)
            time.sleep(5)

@app.route("/")
def home():
    return "24/7 Trading Bot is Alive!"

if __name__ == "__main__":
    threading.Thread(target=trading_loop, daemon=True).start()
    threading.Thread(target=run_telegram, daemon=True).start()
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
