"""Binance DEMO TRADING (USDⓈ-M vadeli) bağlantısı. Sadece demo adresine bağlanır: sahte para.
Anahtarlar GitHub gizli ayarlarından gelir: BINANCE_TESTNET_API_KEY, BINANCE_TESTNET_SECRET."""
import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

# DEMO/TEST adresi. demo-fapi.binance.com GitHub sunucularından (ABD) engelli (451),
# aynı test ortamına testnet.binancefuture.com üzerinden erişilir. Gerçek adres (fapi.binance.com) bilerek kullanılmaz.
BASE = os.getenv("BINANCE_DEMO_BASE", "https://testnet.binancefuture.com")
assert "testnet" in BASE or "demo" in BASE, "Sadece demo/test adresine izin var"

KEY = os.getenv("BINANCE_TESTNET_API_KEY", "")
SECRET = os.getenv("BINANCE_TESTNET_SECRET", "")


def call(method, path, params=None, signed=False):
    params = dict(params or {})
    if signed:
        params["timestamp"] = int(time.time() * 1000)
        params["recvWindow"] = 10000
        q = urllib.parse.urlencode(params)
        q += "&signature=" + hmac.new(SECRET.encode(), q.encode(), hashlib.sha256).hexdigest()
    else:
        q = urllib.parse.urlencode(params)
    url = BASE + path + ("?" + q if q else "")
    req = urllib.request.Request(url, method=method, headers={"X-MBX-APIKEY": KEY} if KEY else {})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Binance demo {e.code}: {e.read().decode()[:300]}") from None


_INFO = {}


def symbol_info(sym):
    """BTC/USDT -> filtreler (adım, min tutar). Vadelide yoksa None."""
    if not _INFO:
        for s in call("GET", "/fapi/v1/exchangeInfo")["symbols"]:
            if s.get("status") == "TRADING" and s.get("contractType") == "PERPETUAL":
                f = {x["filterType"]: x for x in s["filters"]}
                _INFO[s["symbol"]] = {
                    "step": float(f.get("MARKET_LOT_SIZE", f["LOT_SIZE"])["stepSize"]),
                    "min_qty": float(f.get("MARKET_LOT_SIZE", f["LOT_SIZE"])["minQty"]),
                    "min_notional": float(f.get("MIN_NOTIONAL", {}).get("notional", 5)),
                }
    return _INFO.get(sym.replace("/", ""))


def usdt_balance():
    for a in call("GET", "/fapi/v2/balance", signed=True):
        if a["asset"] == "USDT":
            return float(a["balance"]), float(a["availableBalance"])
    return 0.0, 0.0


def positions():
    return [p for p in call("GET", "/fapi/v2/positionRisk", signed=True) if float(p["positionAmt"]) != 0]


if __name__ == "__main__":
    print("Sunucu:", "erişilebilir" if call("GET", "/fapi/v1/ping") == {} else "?")
    print("Anahtar tanımlı:", bool(KEY and SECRET))
    bal, avail = usdt_balance()
    print(f"Demo USDT bakiye: {bal:.2f} (kullanılabilir {avail:.2f})")
    print("Açık demo pozisyon:", len(positions()))
    print("BTC/USDT vadeli bilgisi:", symbol_info("BTC/USDT"))
