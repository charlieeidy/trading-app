from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
import yfinance as yf

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.mount("/static", StaticFiles(directory="/home/ceidsforth/trading-app/static"), name="static")

@app.get("/")
def root():
    return FileResponse("/home/ceidsforth/trading-app/static/index.html")

def calc_rsi(closes, period=14):
    if len(closes) < period + 1:
        return None
    gains, losses = [], []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i-1]
        gains.append(max(d, 0))
        losses.append(max(-d, 0))
    avg_gain = sum(gains[-period:]) / period
    avg_loss = sum(losses[-period:]) / period
    if avg_loss == 0:
        return 100.0
    return round(100 - (100 / (1 + avg_gain / avg_loss)), 1)

def calc_sma(closes, period):
    if len(closes) < period:
        return None
    return round(sum(closes[-period:]) / period, 2)

def calc_macd(closes):
    if len(closes) < 26:
        return None, None
    def ema(data, period):
        k = 2 / (period + 1)
        e = data[0]
        for v in data[1:]:
            e = v * k + e * (1 - k)
        return e
    ema12 = ema(closes[-26:], 12)
    ema26 = ema(closes[-26:], 26)
    macd_line = ema12 - ema26
    signal = ema(closes[-9:], 9) if len(closes) >= 35 else macd_line
    return round(macd_line, 4), round(signal, 4)

def calc_bollinger(closes, period=20):
    if len(closes) < period:
        return None, None
    sma = sum(closes[-period:]) / period
    std = (sum((x - sma) ** 2 for x in closes[-period:]) / period) ** 0.5
    return round(sma + 2 * std, 2), round(sma - 2 * std, 2)

def analyse_closes(price, closes, prev_close):
    rsi = calc_rsi(closes)
    sma20 = calc_sma(closes, 20)
    sma50 = calc_sma(closes, 50)
    macd_line, macd_signal = calc_macd(closes)
    bb_upper, bb_lower = calc_bollinger(closes)
    support = round(min(closes[-20:]), 2) if len(closes) >= 20 else None
    resistance = round(max(closes[-20:]), 2) if len(closes) >= 20 else None

    buy_signals = 0
    sell_signals = 0

    rsi_signal = "HOLD"
    if rsi:
        if rsi < 35: rsi_signal = "BUY"; buy_signals += 1
        elif rsi > 65: rsi_signal = "SELL"; sell_signals += 1

    ma_signal = "HOLD"
    if sma50:
        if price > sma50 * 1.01: ma_signal = "BUY"; buy_signals += 1
        elif price < sma50 * 0.99: ma_signal = "SELL"; sell_signals += 1

    macd_sig = "HOLD"
    if macd_line is not None and macd_signal is not None:
        if macd_line > macd_signal: macd_sig = "BUY"; buy_signals += 1
        else: macd_sig = "SELL"; sell_signals += 1

    bb_signal = "HOLD"
    if bb_upper and bb_lower:
        if price < bb_lower: bb_signal = "BUY"; buy_signals += 1
        elif price > bb_upper: bb_signal = "SELL"; sell_signals += 1

    trend = "Sideways"
    if sma20 and sma50:
        if sma20 > sma50 and price > sma20: trend = "Uptrend"
        elif sma20 < sma50 and price < sma20: trend = "Downtrend"

    overall = "HOLD"
    strength = 5
    if buy_signals >= 3: overall = "BUY"; strength = min(6 + buy_signals, 10)
    elif buy_signals >= 2: overall = "BUY"; strength = 6
    elif sell_signals >= 3: overall = "SELL"; strength = min(6 + sell_signals, 10)
    elif sell_signals >= 2: overall = "SELL"; strength = 6

    return {
        "overall": overall,
        "strength": strength,
        "trend": trend,
        "indicators": {
            "rsi": rsi, "rsiSignal": rsi_signal,
            "sma20": sma20, "sma50": sma50, "maSignal": ma_signal,
            "macdLine": macd_line, "macdSignal": macd_signal, "macdSig": macd_sig,
            "bbUpper": bb_upper, "bbLower": bb_lower, "bbSignal": bb_signal,
        },
        "support": support,
        "resistance": resistance,
    }

@app.get("/api/analyse/{ticker}")
def analyse(ticker: str, period: str = "3mo"):
    t = ticker.upper()
    try:
        stock = yf.Ticker(t)
        info = stock.fast_info

        if period == "1d":
            hist = stock.history(period="1d", interval="5m")
        elif period == "1mo":
            hist = stock.history(period="1mo", interval="1h")
        elif period == "3mo":
            hist = stock.history(period="3mo", interval="1d")
        elif period == "1y":
            hist = stock.history(period="1y", interval="1d")
        else:
            hist = stock.history(period="3mo", interval="1d")

        hist_daily = stock.history(period="6mo", interval="1d")
        news = stock.news or []
    except Exception as e:
        raise HTTPException(status_code=404, detail="Could not fetch data for: " + t)

    if hist.empty or hist_daily.empty:
        raise HTTPException(status_code=404, detail="No data found for: " + t)

    closes = [round(float(x), 2) for x in hist["Close"].tolist()]
    daily_closes = [round(float(x), 2) for x in hist_daily["Close"].tolist()]
    price = round(float(info.last_price or closes[-1]), 2)
    prev_close = round(float(info.previous_close or daily_closes[-2]), 2)
    change = round(price - prev_close, 2)
    change_pct = round((change / prev_close) * 100, 2) if prev_close else 0
    day_high = round(float(info.day_high or price), 2)
    day_low = round(float(info.day_low or price), 2)

    signals = analyse_closes(price, daily_closes, prev_close)

    if period == "1d":
        labels = [x.strftime("%H:%M") for x in hist.index.tolist()]
    elif period == "1mo":
        labels = [x.strftime("%d %b") for x in hist.index.tolist()]
    else:
        labels = [x.strftime("%d %b") for x in hist.index.tolist()]

    news_list = []
    for item in news[:5]:
        content = item.get("content", {})
        title = content.get("title", "") if isinstance(content, dict) else ""
        provider = content.get("provider", {})
        source = provider.get("displayName", "") if isinstance(provider, dict) else ""
        if title:
            news_list.append({"headline": title, "source": source})

    return {
        "ticker": t,
        "marketOpen": info.last_price is not None,
        "quote": {
            "price": price,
            "change": change,
            "changePercent": change_pct,
            "high": day_high,
            "low": day_low,
            "prevClose": prev_close,
        },
        **signals,
        "stopLoss": round(price * 0.95, 2),
        "target1": round(price * 1.05, 2),
        "target2": round(price * 1.10, 2),
        "candles": {"labels": labels, "closes": closes},
        "news": news_list,
    }

@app.get("/api/scanner")
def scanner():
    watchlist = [
        "AAPL","MSFT","NVDA","TSLA","AMZN","GOOGL","META","AMD","NFLX",
        "SPY","QQQ","DIA","GLD","VUKE","ISF",
        "BABA","UBER","SHOP","PYPL","SQ","COIN","PLTR","ARM"
    ]
    results = []
    for t in watchlist:
        try:
            stock = yf.Ticker(t)
            info = stock.fast_info
            hist = stock.history(period="6mo", interval="1d")
            if hist.empty:
                continue
            closes = [round(float(x), 2) for x in hist["Close"].tolist()]
            price = round(float(info.last_price or closes[-1]), 2)
            prev_close = round(float(info.previous_close or closes[-2]), 2)
            change_pct = round(((price - prev_close) / prev_close) * 100, 2) if prev_close else 0
            signals = analyse_closes(price, closes, prev_close)
            if signals["overall"] != "HOLD" and signals["strength"] >= 6:
                results.append({
                    "ticker": t,
                    "price": price,
                    "changePercent": change_pct,
                    "overall": signals["overall"],
                    "strength": signals["strength"],
                    "trend": signals["trend"],
                    "rsi": signals["indicators"]["rsi"],
                })
        except:
            continue
    results.sort(key=lambda x: x["strength"], reverse=True)
    return results[:10]
