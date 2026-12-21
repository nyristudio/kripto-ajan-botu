"""AYNA MOD: Ana sanal botun (4.600$) açtığı her pozisyonu Binance DEMO hesabında aynı anda,
bütçe oranında küçülterek açar; ana bot kapattığında demo'da da kapatır. Kayıtlar demo_mirror.jsonl'de."""
import datetime as dt
import json
import os

import demo_api as api
import demo_exec

FILE = "demo_mirror.jsonl"
FEE = 0.0005
SCALE = float(os.getenv("MIRROR_CASH", "200")) / float(os.getenv("START_CASH", "4600"))
OPEN = {}   # ana pozisyon id -> demo bilgisi


def _rec(r):
    with open(FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _load():
    if not os.path.exists(FILE):
        return False
    for l in open(FILE, encoding="utf-8"):
        r = json.loads(l)
        if r["type"] == "open":
            OPEN[r["id"]] = r
        elif r["type"] == "close":
            OPEN.pop(r["id"], None)
    return True


def start(main_positions):
    """İlk açılışta demo hesabı temizler ve ana botun açık pozisyonlarını kopyalar."""
    if _load():
        return
    for p in api.positions():  # eski bağımsız demo botunun pozisyonları
        amt = float(p["positionAmt"])
        api.call("POST", "/fapi/v1/order", {"symbol": p["symbol"], "side": "SELL" if amt > 0 else "BUY",
                                             "type": "MARKET", "quantity": abs(amt), "reduceOnly": "true"}, signed=True)
    _rec({"type": "reset", "ts": dt.datetime.now(dt.timezone.utc).isoformat()})
    for p in main_positions.values():
        opened(p)


def opened(p):
    m = (p.get("margin_usd") or 0) * SCALE
    try:
        qty, fill, oid = demo_exec.open_position(dict(p, margin_usd=m))
    except Exception as e:
        _rec({"type": "skip", "id": p["id"], "symbol": p["symbol"], "why": str(e)[:120],
              "ts": dt.datetime.now(dt.timezone.utc).isoformat()})
        return
    r = {"type": "open", "id": p["id"], "symbol": p["symbol"], "action": p["action"], "qty": qty,
         "fill": fill, "margin": round(m, 2), "lev": p.get("leverage"), "ts": dt.datetime.now(dt.timezone.utc).isoformat()}
    OPEN[p["id"]] = r
    _rec(r)


def closed(pid, reason):
    o = OPEN.pop(pid, None)
    if not o:
        return
    try:
        fill, oid = demo_exec.close_position({"symbol": o["symbol"], "action": o["action"], "demo_qty": o["qty"]})
        fill = fill or o["fill"]
    except Exception as e:
        print(f"  !! ayna kapanış hatası {o['symbol']}: {e}")
        OPEN[pid] = o
        return
    sgn = 1 if o["action"] == "BUY" else -1
    pnl = sgn * (fill - o["fill"]) * o["qty"] - FEE * o["qty"] * (fill + o["fill"])
    try:  # Binance'in kendi hesapladığı gerçekleşen kâr/zarar (kapanış emri, komisyon dahil)
        pnl = demo_exec.trade_pnl(o["symbol"].replace("/", ""), oid) - FEE * o["qty"] * o["fill"]
    except Exception:
        pass
    _rec({"type": "close", "id": pid, "symbol": o["symbol"], "action": o["action"], "fill": fill,
          "reason": reason, "pnl": round(pnl, 4), "ts": dt.datetime.now(dt.timezone.utc).isoformat()})


def income_since(ms):
    """Binance demo hesabının gelir kaydı: gerçekleşen K/Z + komisyon + fonlama (sayfalı)."""
    out, start = [], ms
    while True:
        rows = api.call("GET", "/fapi/v1/income", {"startTime": start, "limit": 1000}, signed=True)
        out += rows
        if len(rows) < 1000:
            return out
        start = int(rows[-1]["time"]) + 1


def status_md():
    R = [json.loads(l) for l in open(FILE, encoding="utf-8")] if os.path.exists(FILE) else []
    cl = [r for r in R if r["type"] == "close"]
    bal, _ = api.usdt_balance()
    reset = next((r for r in R if r["type"] == "reset"), None)
    t0 = int(dt.datetime.fromisoformat(reset["ts"]).timestamp() * 1000) if reset else 0
    midnight = int(dt.datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    inc = income_since(max(t0, 0))
    realized = sum(float(i["income"]) for i in inc if i["incomeType"] in ("REALIZED_PNL", "COMMISSION", "FUNDING_FEE"))
    today_real = sum(float(i["income"]) for i in inc if int(i["time"]) >= midnight
                     and i["incomeType"] in ("REALIZED_PNL", "COMMISSION", "FUNDING_FEE"))
    wins = sum(1 for i in inc if i["incomeType"] == "REALIZED_PNL" and float(i["income"]) > 0)
    losses = sum(1 for i in inc if i["incomeType"] == "REALIZED_PNL" and float(i["income"]) < 0)
    ps = {p["symbol"]: p for p in api.positions()}
    unreal = sum(float(p.get("unRealizedProfit", 0)) for p in ps.values())
    now = dt.datetime.now().astimezone()
    start = float(os.getenv("MIRROR_CASH", "200"))
    today = today_real + unreal
    used = sum(o["margin"] for o in OPEN.values())
    total = start + realized + unreal
    L = [f"# Kripto demo hesabı — {now:%d.%m.%Y %H:%M}", "",
         f"## 💰 {start:,.0f}$ → {total:,.2f}$ ({total - start:+.2f}$, %{(total / start - 1) * 100:+.1f})", "",
         f"- **Bugün: {today:+.2f}$**",
         f"- Kapanan işlemler ({len(cl)} adet; Binance'e göre {wins} kârlı, {losses} zararlı kapanış): **{realized:+.2f}$** (komisyon dahil)",
         f"- Açık pozisyonlar ({len(OPEN)} adet, şu an kapatılsa): **{unreal:+.2f}$**",
         f"- Kasa: {start + realized:,.2f}$ · pozisyonlarda: {used:,.2f}$ · boş: {max(start + realized - used, 0):,.2f}$",
         f"- Binance demo hesabındaki gerçek bakiye: {bal:,.2f} USDT · açık pozisyon {len(ps)}", "",
         "_Rakamlar Binance demo hesabının kendi kayıtlarından (gerçekleşen kâr/zarar, komisyon, fonlama) alınır._",
         f"_Bu hesap 4.600$'lık ana botun işlemlerini aynen kopyalar; tutarlar 200$'a göre küçültülür (×{SCALE:.4f}). İşlemler Binance demo hesabında gerçek emirle açılıp kapanır._", ""]
    if OPEN:
        L += ["## Açık (demo hesapta)", "| Coin | Yön | Yatırılan | İşlem büyüklüğü | Giriş | K/Z |", "|---|---|---|---|---|---|"]
        for o in OPEN.values():
            p = ps.get(o["symbol"].replace("/", ""), {})
            L.append(f"| {o['symbol'].split('/')[0]} | {'LONG' if o['action'] == 'BUY' else 'SHORT'} {o['lev']}x | "
                     f"{o['margin']:.2f}$ | {o['qty'] * o['fill']:,.0f}$ | {o['fill']:.6g} | {float(p.get('unRealizedProfit', 0)):+.2f}$ |")
    if cl:
        L += ["", "## Son kapananlar", "| Saat | Coin | Yön | Sebep | K/Z |", "|---|---|---|---|---|"]
        for r in cl[::-1][:15]:
            t = dt.datetime.fromisoformat(r["ts"]).astimezone().strftime("%d.%m %H:%M")
            L.append(f"| {t} | {r['symbol'].split('/')[0]} | {'LONG' if r['action'] == 'BUY' else 'SHORT'} | {r['reason']} | {r['pnl']:+.2f}$ |")
    skips = [r for r in R if r["type"] == "skip"][-5:]
    if skips:
        L += ["", "Demo'da açılamayanlar (son 5): " + "; ".join(f"{r['symbol'].split('/')[0]} ({r['why']})" for r in skips)]
    return "\n".join(L) + "\n"
