import os
import time
import threading
import ccxt
import pandas as pd
import telebot
from telebot import types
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

# --- CLICKABLE BUTTON MENU ---
def main_menu():
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    markup.add(
        types.KeyboardButton("▶️ Run Bot"),
        types.KeyboardButton("⏹️ Stop Bot"),
        types.KeyboardButton("📊 Status"),
        types.KeyboardButton("⚙️ Set Amount & Target"),
        types.KeyboardButton("🪙 Switch Coin"),
        types.KeyboardButton("🔄 Reset Session"),
    )
    return markup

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
            bot.send_message(state["chat_id"], text, parse_mode="Markdown", reply_markup=main_menu())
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
        bot.send_message(
            message.chat.id,
            "🤖 *24/7 Crypto Trading Bot Ready!*\n"
            "Tap any button below to control your bot:",
            parse_mode="Markdown",
            reply_markup=main_menu(),
        )

    @bot.message_handler(func=lambda m: m.text == "▶️ Run Bot")
    def btn_run(message):
        state["chat_id"] = message.chat.id
        state["running"] = True
        mode_label = "Binance Demo" if (BINANCE_KEY and BINANCE_SECRET) else "Simulation Mode"
        bot.send_message(
            message.chat.id,
            f"🟢 *Bot Started 24/7!* ({mode_label})\n"
            f"Pair: `{state['symbol']}`\n"
            f"Trade Amount: `${state['amount']}`\n"
            f"Profit Target: `+${state['profit_target']}`\n"
            f"Max Loss: `-${state['max_loss']}`\n\n"
            f"You can lock your phone now. I will message you on every trade!",
            parse_mode="Markdown",
            reply_markup=main_menu(),
        )

    @bot.message_handler(func=lambda m: m.text == "⏹️ Stop Bot")
    def btn_stop(message):
        state["running"] = False
        bot.send_message(message.chat.id, "🔴 *Bot Stopped.*", parse_mode="Markdown", reply_markup=main_menu())

    @bot.message_handler(func=lambda m: m.text == "🔄 Reset Session")
    def btn_reset(message):
        state["running"] = False
        state["session_pnl"] = 0.0
        state["in_position"] = False
        bot.send_message(message.chat.id, "🔄 *Session Reset to $0.00.*", parse_mode="Markdown", reply_markup=main_menu())

    @bot.message_handler(func=lambda m: m.text == "📊 Status")
    def btn_status(message):
        state["chat_id"] = message.chat.id
        try:
            ex = get_exchange()
            price, ema200, rsi, _ = get_indicators(ex, state["symbol"])
            status_icon = "🟢 RUNNING" if state["running"] else "🔴 STOPPED"
            bot.send_message(
                message.chat.id,
                f"📊 *Bot Status:* {status_icon}\n"
                f"Pair: `{state['symbol']}` (`${price:,.2f}`)\n"
                f"200 EMA: `${ema200:,.2f}` | RSI: `{rsi:.1f}`\n"
                f"Amount: `${state['amount']}` | Target: `+${state['profit_target']}`\n"
                f"Session Profit: `${state['session_pnl']:+.2f}`",
                parse_mode="Markdown",
                reply_markup=main_menu(),
            )
        except Exception as e:
            bot.send_message(message.chat.id, f"Error checking market: {e}", reply_markup=main_menu())

    @bot.message_handler(func=lambda m: m.text == "🪙 Switch Coin")
    def btn_coin(message):
        inline = types.InlineKeyboardMarkup(row_width=3)
        inline.add(
            types.InlineKeyboardButton("BTC/USDT", callback_data="coin_BTC/USDT"),
            types.InlineKeyboardButton("ETH/USDT", callback_data="coin_ETH/USDT"),
            types.InlineKeyboardButton("SOL/USDT", callback_data="coin_SOL/USDT"),
        )
        bot.send_message(message.chat.id, "Select a coin pair:", reply_markup=inline)

    @bot.message_handler(func=lambda m: m.text == "⚙️ Set Amount & Target")
    def btn_preset(message):
        inline = types.InlineKeyboardMarkup(row_width=1)
        inline.add(
            types.InlineKeyboardButton("💵 $50 Trade | +$5 Target | -$5 Max Loss", callback_data="set_50_5_5"),
            types.InlineKeyboardButton("💵 $100 Trade | +$15 Target | -$10 Max Loss", callback_data="set_100_15_10"),
            types.InlineKeyboardButton("💵 $250 Trade | +$30 Target | -$20 Max Loss", callback_data="set_250_30_20"),
            types.InlineKeyboardButton("💵 $500 Trade | +$50 Target | -$35 Max Loss", callback_data="set_500_50_35"),
        )
        bot.send_message(message.chat.id, "Tap a preset (or type `/run amount target loss`):", parse_mode="Markdown", reply_markup=inline)

    @bot.callback_query_handler(func=lambda call: True)
    def handle_callbacks(call):
        if call.data.startswith("coin_"):
            state["symbol"] = call.data.split("_")[1]
            bot.answer_callback_query(call.id, f"Coin set to {state['symbol']}")
            bot.send_message(call.message.chat.id, f"✅ Coin pair updated to `{state['symbol']}`", parse_mode="Markdown", reply_markup=main_menu())
        elif call.data.startswith("set_"):
            _, amt, tgt, loss = call.data.split("_")
            state["amount"] = float(amt)
            state["profit_target"] = float(tgt)
            state["max_loss"] = float(loss)
            bot.answer_callback_query(call.id, "Settings updated!")
            bot.send_message(
                call.message.chat.id,
