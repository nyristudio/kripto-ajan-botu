"""Anlık durum: kapanan işlemlerin kârı + açık pozisyonların şu anki (gerçekleşmemiş) kârı."""
import datetime as dt
import json

from binance_data import _get

FEE = 0.0005
R = [json.loads(l) for l in open("signals.jsonl", encoding="utf-8")]
ex = {r["id"]: r for r in R if r.get("type") == "exit"}
open_ = [r for r in R if r.get("type") == "signal" and r["stage"] == "ONAYLANDI" and r["id"] not in ex]
realized = sum(e["pnl_usd_on_100"] for e in ex.values())
now = dt.datetime.now().strftime("%d.%m %H:%M")
L = [f"# Anlık durum ({now})", "", "| Coin | Yön | Kaldıraç | Giriş | Şu an | Teminat getirisi | K/Z ($) |", "|---|---|---|---|---|---|---|"]
unreal = 0.0
for p in open_:
    price = float(_get("ticker/price", {"symbol": p["symbol"].replace("/", "")})["price"])
    m = price / p["price"] - 1
    d = m if p["action"] == "BUY" else -m
    lev = p.get("leverage") or 1
    pnl = 100 * (p.get("size_pct") or 0.1) * lev * (d - 2 * FEE)
    unreal += pnl
    L.append(f"| {p['symbol']} | {'LONG' if p['action'] == 'BUY' else 'SHORT'} | {lev}x | {p['price']:.6g} | {price:.6g} | {(d - 2*FEE)*lev*100:+.1f}% | {pnl:+.2f} |")
L += ["", f"Kapanan işlemler: {len(ex)} adet, {realized:+.2f}$",
      f"Açık pozisyonlar (şu an kapatılsa): {unreal:+.2f}$",
      f"**Toplam: 100$ → {100 + realized + unreal:.2f}$ ({(realized + unreal):+.2f}$)**"]
open("anlik.md", "w", encoding="utf-8").write("\n".join(L) + "\n")
print("\n".join(L))
