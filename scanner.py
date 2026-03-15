import matplotlib
matplotlib.use("Agg")

import asyncio
import aiohttp
import pandas as pd
import requests
import time
import os
import matplotlib.pyplot as plt

from rich.table import Table
from rich.console import Console

console = Console()

print("🚀 Crypto Momentum Scanner Started")

TICKER_URL = "https://api.binance.com/api/v3/ticker/24hr"
KLINE_URL = "https://api.binance.com/api/v3/klines"

BOT_TOKEN = "8492695524:AAGdCx1h1YxPejrgUff01t-7QY3g9yv--4I"
CHAT_ID = "977512452"

ALERT_COOLDOWN = 1800

alert_memory = {}
trade_log = []
trade_stats = {"wins":0,"losses":0,"total":0}

watchlist = {}
volume_radar = {}
sector_heat = {}

sector_map = {
"AI":["FETUSDT","AGIXUSDT","OCEANUSDT"],
"DeFi":["UNIUSDT","AAVEUSDT","COMPUSDT"],
"Layer1":["SOLUSDT","AVAXUSDT","ATOMUSDT","NEARUSDT"],
"Gaming":["IMXUSDT","GALAUSDT","AXSUSDT"],
"Oracles":["LINKUSDT","BANDUSDT"]
}

os.makedirs("charts",exist_ok=True)

# -------------------------
# TELEGRAM ALERT
# -------------------------

def send_telegram_photo(message,image_path):

    url=f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"

    with open(image_path,"rb") as photo:

        payload={"chat_id":CHAT_ID,"caption":message}
        files={"photo":photo}

        try:
            requests.post(url,data=payload,files=files)
        except:
            pass


# -------------------------
# SAVE CHART
# -------------------------

def save_chart(symbol,df):

    df["ema50"]=df["close"].ewm(span=50).mean()

    plt.figure(figsize=(10,5))

    plt.plot(df["close"],label="Price")
    plt.plot(df["ema50"],label="EMA50")

    resistance=df["high"].iloc[-21:-1].max()

    plt.axhline(resistance,linestyle="--",label="Resistance")

    plt.title(symbol)
    plt.legend()

    filename=f"charts/{symbol}_{int(time.time())}.png"

    plt.savefig(filename)
    plt.close()

    return filename


# -------------------------
# MARKET DATA
# -------------------------

async def get_active_symbols(session):

    async with session.get(TICKER_URL) as response:
        tickers=await response.json()

    active=[]

    for t in tickers:

        symbol=t["symbol"]

        if not symbol.endswith("USDT"):
            continue

        change=float(t["priceChangePercent"])
        volume=float(t["quoteVolume"])

        if change>2 and volume>1000000:
            active.append(symbol)

    return active


async def fetch_klines(session,symbol,interval):

    params={"symbol":symbol,"interval":interval,"limit":100}

    async with session.get(KLINE_URL,params=params) as response:
        data=await response.json()

    df=pd.DataFrame(data)

    df=df.iloc[:,:6]
    df.columns=["time","open","high","low","close","volume"]

    df["high"]=df["high"].astype(float)
    df["low"]=df["low"].astype(float)
    df["close"]=df["close"].astype(float)
    df["volume"]=df["volume"].astype(float)

    return df


# -------------------------
# ANALYSIS
# -------------------------

async def analyze_symbol(session,symbol):

    df5=await fetch_klines(session,symbol,"5m")
    df15=await fetch_klines(session,symbol,"15m")

    score=0

    df5["ema50"]=df5["close"].ewm(span=50).mean()
    df15["ema50"]=df15["close"].ewm(span=50).mean()

    price=df5["close"].iloc[-1]

    if price>df5["ema50"].iloc[-1]:
        score+=2

    if df15["close"].iloc[-1]>df15["ema50"].iloc[-1]:
        score+=2

    resistance=df5["high"].iloc[-21:-1].max()

    breakout=False

    if price>resistance:
        breakout=True
        score+=3
    elif price>=resistance*0.98:
        score+=2

    avg_volume=df5["volume"].iloc[-21:-1].mean()
    current_volume=df5["volume"].iloc[-1]

    volume_spike=current_volume/avg_volume

    if volume_spike>1.5:
        score+=2

    last10=df5.iloc[-11:-1]

    if (last10["high"].max()-last10["low"].min())/last10["close"].mean()<0.02:
        score+=2

    volatility=df5["close"].rolling(20).std()

    if volatility.iloc[-1]<volatility.iloc[-20:-1].mean()*0.5:
        score+=2

    prev_low=df5["low"].iloc[-21:-1].min()

    if df5["low"].iloc[-1]<prev_low:
        score+=1

    if score>=6:

        status="BREAKOUT" if breakout else "PRE-BREAKOUT"

        return{
        "symbol":symbol,
        "price":round(price,4),
        "score":score,
        "status":status,
        "df":df5
        }

    return None


# -------------------------
# WIN RATE TRACKER
# -------------------------

async def evaluate_trades(session):

    for trade in trade_log:

        if trade["status"]!="OPEN":
            continue

        if time.time()-trade["time"]<1800:
            continue

        params={"symbol":trade["symbol"],"interval":"5m","limit":1}

        async with session.get(KLINE_URL,params=params) as response:
            data=await response.json()

        price=float(data[0][4])

        change=(price-trade["entry"])/trade["entry"]

        trade_stats["total"]+=1

        if change>0.02:
            trade_stats["wins"]+=1
        else:
            trade_stats["losses"]+=1

        trade["status"]="CLOSED"


# -------------------------
# SCANNER
# -------------------------

async def scanner():

    async with aiohttp.ClientSession() as session:

        await evaluate_trades(session)

        active_symbols=await get_active_symbols(session)

        tasks=[analyze_symbol(session,s) for s in active_symbols]

        results=await asyncio.gather(*tasks)

        signals=[r for r in results if r is not None]

        ranked=sorted(signals,key=lambda x:x["score"],reverse=True)

        console.print("\n📊 SCAN RESULTS\n")

        for coin in ranked[:10]:

            console.print(
            coin["symbol"],
            coin["score"],
            coin["status"]
            )

        for coin in ranked:

            if coin["score"]>=7 and coin["status"]=="BREAKOUT":

                message=f"""
🚨 MOMENTUM BREAKOUT

{coin['symbol']}
Price: {coin['price']}
Score: {coin['score']}/12
"""

                current_time=time.time()

                last_alert=alert_memory.get(coin["symbol"],0)

                if current_time-last_alert>ALERT_COOLDOWN:

                    chart=save_chart(coin["symbol"],coin["df"])

                    send_telegram_photo(message,chart)

                    trade_log.append({
                    "symbol":coin["symbol"],
                    "entry":coin["price"],
                    "time":time.time(),
                    "status":"OPEN"
                    })

                    alert_memory[coin["symbol"]]=current_time


# -------------------------
# MAIN LOOP
# -------------------------

async def main():

    while True:

        try:

            await scanner()

        except Exception as e:

            console.print("Scanner Error:",e)

        await asyncio.sleep(60)


asyncio.run(main())