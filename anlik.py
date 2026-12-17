"""Anlık durum: kapanan işlemlerin kârı + açık pozisyonların şu anki (gerçekleşmemiş) kârı.
Canlı takip botu bu dosyayı her dakika günceller. Elle: python anlik.py"""
import datetime as dt
import json

FEE = 0.0005


def build(records, price_of, start=None):
    import os
    start = start or float(os.getenv("START_CASH", "100"))
    ex = {r["id"]: r for r in records if r.get("type") == "exit"}
    open_ = [r for r in records if r.get("type") == "signal" and r["stage"] == "ONAYLANDI" and r["id"] not in ex]
    realized = sum(e["pnl_usd_on_100"] for e in ex.values())
    unreal, rows, used = 0.0, [], 0.0
    for p in open_:
        try:
            price = float(price_of(p["symbol"]))
        except Exception:
            continue
        m = price / p["price"] - 1
        d = m if p["action"] == "BUY" else -m
        lev = p.get("leverage") or 1
        margin = p.get("margin_usd") or start * (p.get("size_pct") or 0.1)
        used += margin
        pnl = margin * lev * (d - 2 * FEE)
        unreal += pnl
        since = dt.datetime.fromisoformat(p["ts"]).astimezone().strftime("%H:%M")
        rows.append(f"| {p['symbol'].split('/')[0]} | {'LONG' if p['action'] == 'BUY' else 'SHORT'} {lev}x | "
                    f"{margin:,.2f}$ | {margin * lev:,.0f}$ | {since} | {p['price']:.6g} | {price:.6g} | {float(p['stop_loss']):.6g} | {float(p['take_profit']):.6g} | {pnl:+.2f}$ |")
    tz = dt.datetime.now().astimezone()
    today_pnl = unreal + sum(e["pnl_usd_on_100"] for e in ex.values()
                             if dt.datetime.fromisoformat(e["ts"]).astimezone().date() == tz.date())
    total = start + realized + unreal
    L = [f"# Anlık durum — {tz:%d.%m.%Y %H:%M}", "",
         f"## 💰 {start:,.0f}$ → {total:,.2f}$ ({realized + unreal:+.2f}$)", "",
         f"- **Bugün: {today_pnl:+,.2f}$** (hedef en az +{os.getenv('DAILY_GOAL', '-')}$, günlük zarar sınırı −{float(os.getenv('DAILY_STOP', '0')):,.0f}$)",
         f"- Kapanan işlemler ({len(ex)} adet): **{realized:+.2f}$**",
         f"- Açık pozisyonlar ({len(rows)} adet, şu an kapatılsa): **{unreal:+.2f}$**",
         f"- Kasa: {start + realized:,.2f}$ · pozisyonlarda teminat: {used:,.2f}$ · boş: {max(start + realized - used, 0):,.2f}$", ""]
    if rows:
        L += ["## Açık pozisyonlar", "Yatırılan: kasadan ayrılan para. İşlem büyüklüğü: yatırılan × kaldıraç.", "| Coin | Yön | Yatırılan (teminat) | İşlem büyüklüğü | Giriş saati | Giriş | Şu an | Stop | İlk hedef | K/Z |",
              "|---|---|---|---|---|---|---|---|---|---|"] + rows
    closed = sorted(ex.values(), key=lambda e: e["ts"], reverse=True)[:10]
    if closed:
        sig = {r["id"]: r for r in records if r.get("type") == "signal"}
        L += ["", "## Son kapanan işlemler", "| Çıkış saati | Coin | Yön | Yatırılan (teminat) | İşlem büyüklüğü | Sebep | Çıkış fiyatı | K/Z |",
              "|---|---|---|---|---|---|---|---|"]
        for e in closed:
            p = sig.get(e["id"], {})
            m = p.get("margin_usd") or start * (p.get("size_pct") or 0.1)
            lv = p.get("leverage") or 1
            t = dt.datetime.fromisoformat(e["ts"]).astimezone().strftime("%d.%m %H:%M")
            L.append(f"| {t} | {e['symbol'].split('/')[0]} | {'LONG' if e['action'] == 'BUY' else 'SHORT'} {lv}x | "
                     f"{m:,.2f}$ | {m * lv:,.0f}$ | {e['reason']} | {e['exit_price']:.6g} | {e['pnl_usd_on_100']:+.2f}$ |")
    L += ["", "Komitenin son tartışmaları: tartisma.md", "", "_Bot bu dosyayı her dakika günceller. Gerçek işlem yoktur, sanal hesaptır._"]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    from binance_data import _get
    recs = [json.loads(l) for l in open("signals.jsonl", encoding="utf-8") if l.strip()]
    text = build(recs, lambda s: _get("ticker/price", {"symbol": s.replace("/", "")})["price"])
    open("anlik.md", "w", encoding="utf-8").write(text)
    print(text)
