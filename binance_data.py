"""Binance'in herkese açık piyasa verisi (salt okunur, anahtar gerekmez).
data-api.binance.vision, bulut sunucularından da erişilebilen resmi yalnızca-veri adresidir."""
import json
import urllib.parse
import urllib.request

BASE = "https://data-api.binance.vision/api/v3/klines"


def fetch_klines(symbol, interval="1h", limit=100, since_ms=None):
    """ccxt ile aynı biçimde döner: [[ts, open, high, low, close, volume], ...]"""
    params = {"symbol": symbol.replace("/", ""), "interval": interval, "limit": limit}
    if since_ms is not None:
        params["startTime"] = since_ms
    url = BASE + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=20) as r:
        rows = json.load(r)
    return [[int(k[0]), float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5])] for k in rows]
