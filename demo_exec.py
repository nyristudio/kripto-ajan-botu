"""Botun kararlarını Binance DEMO hesabında gerçekten uygular (sahte para).
Açılış: kaldıracı ayarla, piyasa emriyle gir. Kapanış: ters yönde reduceOnly piyasa emri."""
import math
import time

import demo_api as api


def _qty(sym, notional, price):
    info = api.symbol_info(sym)
    if not info:
        raise RuntimeError("bu coin demo vadelide yok")
    step = info["step"]
    q = math.floor(notional / price / step) * step
    q = float(f"{q:.10f}")
    if q < info["min_qty"] or q * price < info["min_notional"]:
        raise RuntimeError(f"işlem çok küçük (en az {info['min_notional']:.0f}$ işlem büyüklüğü gerekiyor)")
    return q


def _fill(sym, o):
    """Piyasa emrinin gerçek ortalama dolum fiyatı (cevapta 0 gelirse emri sorgula)."""
    px = float(o.get("avgPrice") or 0)
    tries = 0
    while not px and tries < 5:
        time.sleep(0.6)
        q = api.call("GET", "/fapi/v1/order", {"symbol": sym, "orderId": o["orderId"]}, signed=True)
        px = float(q.get("avgPrice") or 0)
        tries += 1
    return px or None


def trade_pnl(sym, order_id):
    """Bir emrin Binance'teki gerçekleşen kâr/zararı (komisyon düşülmüş)."""
    ts = api.call("GET", "/fapi/v1/userTrades", {"symbol": sym, "orderId": order_id}, signed=True)
    return sum(float(t["realizedPnl"]) - float(t["commission"]) for t in ts)


def open_position(rec):
    """rec: onaylanan sinyal kaydı. Başarılıysa (qty, dolum fiyatı) döner, olmazsa hata fırlatır."""
    sym = rec["symbol"].replace("/", "")
    lev = int(rec.get("leverage") or 1)
    api.call("POST", "/fapi/v1/leverage", {"symbol": sym, "leverage": lev}, signed=True)
    qty = _qty(rec["symbol"], rec["margin_usd"] * lev, rec["price"])
    o = api.call("POST", "/fapi/v1/order", {"symbol": sym, "side": "BUY" if rec["action"] == "BUY" else "SELL",
                                             "type": "MARKET", "quantity": qty, "newOrderRespType": "RESULT"},
                 signed=True)
    fill = _fill(sym, o) or rec["price"]
    return qty, fill, o.get("orderId")


def close_position(pos):
    """Pozisyonu demo hesapta kapatır, dolum fiyatını döndürür (olmazsa None)."""
    if not pos.get("demo_qty"):
        return None
    sym = pos["symbol"].replace("/", "")
    o = api.call("POST", "/fapi/v1/order", {"symbol": sym, "side": "SELL" if pos["action"] == "BUY" else "BUY",
                                             "type": "MARKET", "quantity": pos["demo_qty"], "reduceOnly": "true",
                                             "newOrderRespType": "RESULT"}, signed=True)
    return _fill(sym, o), o.get("orderId")


def account_line():
    bal, avail = api.usdt_balance()
    ps = api.positions()
    upnl = sum(float(p.get("unRealizedProfit", 0)) for p in ps)
    return (f"- **Binance demo hesabı (gerçek emirler, sahte para):** bakiye {bal:,.2f} USDT · "
            f"açık pozisyon {len(ps)} · gerçekleşmemiş K/Z {upnl:+,.2f}$")
