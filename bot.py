import streamlit as st
import ccxt
import pandas as pd
import time

# --- PAGE SETUP ---
st.set_page_config(page_title="My Crypto Trading Bot", page_icon="📈", layout="centered")
st.title("📈 Smart Crypto Trading Bot")
st.caption("Trend + Pullback Strategy • Auto-Stops at Profit Target")

# --- SIDEBAR: API & MODE SETTINGS ---
st.sidebar.header("🔌 Exchange Connection")
mode = st.sidebar.radio("Trading Mode", ["Simulation (Live Market Feed)", "Binance Demo Account"])
api_key = st.sidebar.text_input("Binance Demo API Key", type="password")
api_secret = st.sidebar.text_input("Binance Demo Secret Key", type="password")

# --- MAIN CONTROLS ---
st.subheader("1. Set Your Trade Instructions")
col1, col2 = st.columns(2)
with col1:
    symbol = st.selectbox("Coin Pair", ["BTC/USDT", "ETH/USDT", "SOL/USDT"])
    trade_amount = st.number_input("Trade Amount (USDT)", min_value=10.0, value=100.0, step=10.0)
with col2:
    profit_target = st.number_input("Session Profit Target (USDT)", min_value=1.0, value=15.0, step=1.0)
    max_loss = st.number_input("Max Session Loss (USDT)", min_value=1.0, value=10.0, step=1.0)

# --- SESSION STATE (BOT MEMORY) ---
if "running" not in st.session_state:
    st.session_state.running = False
if "session_pnl" not in st.session_state:
    st.session_state.session_pnl = 0.0
if "in_position" not in st.session_state:
    st.session_state.in_position = False
if "entry_price" not in st.session_state:
    st.session_state.entry_price = 0.0
if "logs" not in st.session_state:
    st.session_state.logs = []

def add_log(msg):
    timestamp = time.strftime("%H:%M:%S")
    st.session_state.logs.insert(0, f"[{timestamp}] {msg}")

# --- START / STOP BUTTONS ---
btn1, btn2, btn3 = st.columns(3)
with btn1:
    if st.button("▶️ Run Bot", use_container_width=True, type="primary"):
        st.session_state.running = True
        add_log(f"Bot started! Amount: ${trade_amount} | Target: +${profit_target}")
with btn2:
    if st.button("⏹️ Stop Bot", use_container_width=True):
        st.session_state.running = False
        add_log("Bot stopped manually.")
with btn3:
    if st.button("🔄 Reset Session", use_container_width=True):
        st.session_state.running = False
        st.session_state.session_pnl = 0.0
        st.session_state.in_position = False
        st.session_state.logs = []

# --- LIVE METRICS DASHBOARD ---
st.divider()
m1, m2, m3 = st.columns(3)
m1.metric("Status", "🟢 RUNNING" if st.session_state.running else "🔴 STOPPED")
m2.metric("Session Profit", f"${st.session_state.session_pnl:.2f}", delta=f"Target: ${profit_target}")
m3.metric("Open Trade", "YES" if st.session_state.in_position else "NONE")

# --- MARKET DATA & STRATEGY ENGINE ---
def get_exchange():
    if mode == "Binance Demo Account" and api_key and api_secret:
        exchange = ccxt.binance({
            "apiKey": api_key,
            "secret": api_secret,
            "enableRateLimit": True,
        })
        exchange.set_sandbox_mode(True)
        return exchange
    # Uses Kraken for live public market feed (works globally with zero geo-blocks)
    return ccxt.kraken({"enableRateLimit": True})

def check_market(exchange, pair):
    bars = exchange.fetch_ohlcv(pair, timeframe="5m", limit=210)
    df = pd.DataFrame(bars, columns=["time", "open", "high", "low", "close", "volume"])
    
    # Calculate 200 EMA
    df["ema200"] = df["close"].ewm(span=200, adjust=False).mean()
    
    # Calculate 14 RSI
    delta = df["close"].diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
    rs = gain / loss
    df["rsi"] = 100 - (100 / (1 + rs))
    
    latest = df.iloc[-1]
    prev = df.iloc[-2]
    return latest["close"], latest["ema200"], latest["rsi"], prev["rsi"]

# --- BOT EXECUTION LOOP ---
if st.session_state.running:
    try:
        ex = get_exchange()
        price, ema200, rsi, prev_rsi = check_market(ex, symbol)
        st.info(f"Live {symbol}: **${price:,.2f}** | 200 EMA: **${ema200:,.2f}** | RSI: **{rsi:.1f}**")

        # 1. Manage Open Position
        if st.session_state.in_position:
            pct_change = (price - st.session_state.entry_price) / st.session_state.entry_price
            unrealized_pnl = trade_amount * pct_change
            st.write(f"Current Trade PnL: **${unrealized_pnl:+.2f}** ({pct_change*100:+.2f}%)")

            # Take Profit (+3.0%) or Stop Loss (-1.5%)
            if pct_change >= 0.03 or pct_change <= -0.015:
                if mode == "Binance Demo Account" and api_key:
                    qty = round(trade_amount / st.session_state.entry_price, 5)
                    ex.create_market_sell_order(symbol, qty)
                
                st.session_state.session_pnl += unrealized_pnl
                st.session_state.in_position = False
                reason = "Take-Profit Hit" if pct_change >= 0.03 else "Stop-Loss Hit"
                add_log(f"SOLD {symbol} at ${price:,.2f} ({reason}) | PnL: ${unrealized_pnl:+.2f}")

        # 2. Look for New Buy Signal
        elif not st.session_state.in_position:
            # Rule: Price above 200 EMA (Uptrend) AND RSI recovers above 35 from oversold
            if price > ema200 and prev_rsi < 35 and rsi >= 35:
                if mode == "Binance Demo Account" and api_key:
                    qty = round(trade_amount / price, 5)
                    ex.create_market_buy_order(symbol, qty)
                
                st.session_state.in_position = True
                st.session_state.entry_price = price
                add_log(f"BOUGHT {symbol} at ${price:,.2f} | Amount: ${trade_amount}")

        # 3. Check Session Profit Target or Max Loss
        if st.session_state.session_pnl >= profit_target:
            st.session_state.running = False
            add_log(f"🎉 PROFIT TARGET REACHED (${st.session_state.session_pnl:.2f})! Bot stopped automatically.")
            st.success("🎉 Profit Target Reached! Bot stopped automatically.")
            st.rerun()
        elif st.session_state.session_pnl <= -max_loss:
            st.session_state.running = False
            add_log(f"🛑 MAX LOSS LIMIT HIT (${st.session_state.session_pnl:.2f}). Bot stopped for safety.")
            st.error("🛑 Max Loss Limit Reached. Bot stopped automatically.")
            st.rerun()

        # Refresh every 10 seconds while running
        time.sleep(10)
        st.rerun()

    except Exception as e:
        st.error(f"Connection notice: {e}")
        time.sleep(10)
        st.rerun()

# --- ACTIVITY LOG ---
st.subheader("📋 Bot Activity Log")
if st.session_state.logs:
    for entry in st.session_state.logs:
        st.text(entry)
else:
    st.caption("No activity yet. Set your numbers above and tap 'Run Bot'.")
