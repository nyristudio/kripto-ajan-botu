"""Binance TESTNET bağlantısı (ccxt) ve basit göstergeler."""
from config import CONFIG


def indicators(ohlcv):
    """ohlcv: [[ts, open, high, low, close, vol], ...] -> özet göstergeler."""
    closes = [c[4] for c in ohlcv]
    if len(closes) < 30:
        return {"price": closes[-1] if closes else None}

    def sma(n):
        return sum(closes[-n:]) / n

    gains, losses = [], []
    for a, b in zip(closes[-15:-1], closes[-14:]):
        d = b - a
        gains.append(max(d, 0))
        losses.append(max(-d, 0))
    avg_g, avg_l = sum(gains) / 14, sum(losses) / 14
    rsi = 100.0 if avg_l == 0 else 100 - 100 / (1 + avg_g / avg_l)

    trs = [max(h - l, abs(h - pc), abs(l - pc))
           for (_, _, h, l, _, _), pc in zip(ohlcv[-14:], closes[-15:-1])]
    atr = sum(trs) / 14

    return {
        "price": closes[-1],
        "sma_20": round(sma(20), 4),
        "sma_50": round(sma(50), 4) if len(closes) >= 50 else None,
        "rsi_14": round(rsi, 2),
        "atr_14": round(atr, 4),
        "change_24_bars_pct": round((closes[-1] / closes[-24] - 1) * 100, 2),
    }


class Exchange:
    def __init__(self):
        import ccxt
        if not CONFIG.testnet:
            raise RuntimeError("Bu bot yalnızca testnet için yazıldı.")
        self.ex = ccxt.binance({
            "apiKey": CONFIG.binance_api_key,
            "secret": CONFIG.binance_secret,
            "enableRateLimit": True,
        })
        self.ex.set_sandbox_mode(True)  # <-- testnet

    def market_snapshot(self, symbol):
        ohlcv = self.ex.fetch_ohlcv(symbol, CONFIG.timeframe, limit=100)
        return indicators(ohlcv)

    def balance_usdt(self):
        bal = self.ex.fetch_balance()
        return float(bal.get("USDT", {}).get("free", 0.0))

    def position_amount(self, symbol):
        base = symbol.split("/")[0]
        bal = self.ex.fetch_balance()
        return float(bal.get(base, {}).get("free", 0.0))

    def market_buy(self, symbol, usdt_amount, price):
        amount = float(self.ex.amount_to_precision(symbol, usdt_amount / price))
        return self.ex.create_market_buy_order(symbol, amount)

    def market_sell(self, symbol, amount):
        amount = float(self.ex.amount_to_precision(symbol, amount))
        return self.ex.create_market_sell_order(symbol, amount)
