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


STABLES = {"USDC", "FDUSD", "TUSD", "USDP", "DAI", "BUSD", "EUR", "AEUR", "USD1", "PYUSD",
           "RLUSD", "XUSD", "USDE", "EURI", "PAXG", "WBTC", "WBETH", "BFUSD", "XAUT"}


def _get(path, params=None):
    url = "https://data-api.binance.vision/api/v3/" + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=20) as r:
        return json.load(r)


def top_usdt_symbols(n=20):
    """24 saatlik işlem hacmine göre en likit n USDT paritesi (stabil coin ve kaldıraçlı tokenlar hariç)."""
    rows = _get("ticker/24hr")
    out = []
    for r in rows:
        s = r["symbol"]
        if not s.endswith("USDT"):
            continue
        base = s[:-4]
        price, chg = float(r["lastPrice"]), abs(float(r["priceChangePercent"]))
        hi, lo = float(r["highPrice"]), float(r["lowPrice"])
        if base in STABLES or base.endswith(("UP", "DOWN", "BULL", "BEAR", "USD")) or price <= 0:
            continue
        # Tokenize hisse senetleri (ör. NVDAB, SOXLB) kripto değil: ele
        if len(base) >= 5 and base.endswith("B"):
            continue
        # Stabil coin tespiti: fiyat 1$ civarında ve gün içi aralık çok dar ise ele
        if 0.95 <= price <= 1.05 and (hi - lo) / price < 0.01:
            continue
        if lo <= 0 or (hi - lo) / lo < 0.005:  # hiç hareket etmeyen parite
            continue
        out.append((float(r["quoteVolume"]), base))
    return [f"{b}/USDT" for _, b in sorted(out, reverse=True)[:n]]
