"""Sinyal doğruluk raporu. signals.jsonl'deki her sinyali, sonraki gerçek Binance mumlarıyla puanlar.

Kurallar (her sinyal için --horizon saat içinde, 15 dakikalık mumlarla):
  BUY : önce hedef (take_profit) görülürse DOĞRU, önce stop görülürse YANLIŞ.
        İkisi de görülmezse süre sonunda fiyat yukarıdaysa DOĞRU, aşağıdaysa YANLIŞ.
        Aynı mumda ikisi birden görülürse temkinli davranılır: YANLIŞ.
  SELL: BUY'un tersi.
  HOLD: süre boyunca fiyat ±%2'nin dışına çıkmadıysa DOĞRU (büyük bir hareket kaçırılmadı).
  Süresi henüz dolmamış sinyaller "BEKLİYOR" sayılır.

Kullanım: python report.py [--horizon 4]
"""
import argparse
import os
import datetime as dt
import json
from collections import defaultdict

HOLD_BAND = 0.02


def binance_fetch(symbol, since_ms, limit):
    from binance_data import fetch_klines
    return fetch_klines(symbol, "15m", limit=limit, since_ms=since_ms)


def grade(sig, candles, horizon_h, now):
    t0 = dt.datetime.fromisoformat(sig["ts"])
    if now < t0 + dt.timedelta(hours=horizon_h):
        return "BEKLİYOR", None, None
    n = int(horizon_h * 4)
    cs = candles[:n]
    if not cs:
        return "VERİ YOK", None, None
    p, act = sig["price"], sig["action"]
    end_move = cs[-1][4] / p - 1
    if act == "HOLD":
        hi = max(c[2] for c in cs) / p - 1
        lo = min(c[3] for c in cs) / p - 1
        return ("DOĞRU" if hi < HOLD_BAND and lo > -HOLD_BAND else "YANLIŞ"), end_move, None
    sl, tp = sig.get("stop_loss"), sig.get("take_profit")
    try:
        sl, tp = float(sl), float(tp)
    except (TypeError, ValueError):
        sl = tp = None
    for _, _, h, l, _, _ in cs:
        if sl is None:
            break
        if act == "BUY":
            hit_sl, hit_tp = l <= sl, h >= tp
        else:
            hit_sl, hit_tp = h >= sl, l <= tp
        if hit_sl:
            return "YANLIŞ", end_move, -abs(sl / p - 1)
        if hit_tp:
            return "DOĞRU", end_move, abs(tp / p - 1)
    good = end_move > 0 if act == "BUY" else end_move < 0
    return ("DOĞRU" if good else "YANLIŞ"), end_move, (end_move if act == "BUY" else -end_move)


FEE = 0.0005      # vadeli taker komisyonu (giriş + çıkış ayrı ayrı), nominal tutar üzerinden
ACCOUNT = float(os.getenv("START_CASH", "100"))   # sanal hesap


def leverage_section(done):
    """Onaylanan AL/SAT sinyallerini kaldıraçla sanal olarak işletir."""
    trades = [r for r in done if r["action"] in ("BUY", "SELL") and r.get("exit_move") is not None]
    if not trades:
        return []
    L = ["", "## Kaldıraçlı sanal sonuç (gerçek işlem yok)",
         f"Her sinyal, sanal {ACCOUNT:.0f}$ hesabın `size_pct` kadarı teminat olarak kullanılıp önerilen kaldıraçla "
         "açılmış gibi hesaplanır. Komisyon dahil, fonlama ücreti hariç. Fiyatlar spot piyasadan alınır.",
         "| Aşama | İşlem | Kârlı | Toplam K/Z ($) |", "|---|---|---|---|"]
    def pnl(r):
        lev = r.get("leverage") or 1
        margin = r.get("margin_usd") or ACCOUNT * (r.get("size_pct") or 0.1)
        return margin * lev * (r["exit_move"] - 2 * FEE)
    for st in ("ONAYLANDI", "risk reddetti", "kırmızı takım veto", "yönetici iptal"):
        rs = [r for r in trades if r["stage"] == st]
        if rs:
            tot = sum(pnl(r) for r in rs)
            L.append(f"| {st} | {len(rs)} | {sum(pnl(r) > 0 for r in rs)} | {tot:+.2f} |")
    ok = [r for r in trades if r["stage"] == "ONAYLANDI"]
    if ok:
        tot = sum(pnl(r) for r in ok)
        best = max(ok, key=pnl); worst = min(ok, key=pnl)
        L += ["", f"**Sadece onaylanan sinyaller uygulansaydı: {ACCOUNT:.0f}$ → {ACCOUNT + tot:.2f}$ ({tot / ACCOUNT:+.1%})**",
              f"En iyi işlem: {best['symbol']} {best['action']} {best.get('leverage') or 1}x → {pnl(best):+.2f}$ · "
              f"En kötü işlem: {worst['symbol']} {worst['action']} {worst.get('leverage') or 1}x → {pnl(worst):+.2f}$"]
    return L


def live_log(rows):
    """Canlı takipte açılan sanal pozisyonların giriş/çıkış saatleri: Binance grafiğinden kontrol için."""
    live = [r for r in rows if r.get("type") == "signal" and r["stage"] == "ONAYLANDI"]
    if not live:
        return []
    fmt = lambda ts: dt.datetime.fromisoformat(ts).astimezone().strftime("%d.%m %H:%M")
    L = ["", "## Canlı işlem günlüğü (Binance'ten saatine bakarak kontrol et)",
         "| Giriş | Coin | Yön | Kaldıraç | Giriş fiyatı | Stop | Hedef | Çıkış | Çıkış fiyatı | Sebep | Teminat getirisi |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in live:
        ex = r.get("exit")
        yon = "LONG (AL)" if r["action"] == "BUY" else "SHORT (SAT)"
        sl = f"{float(r['stop_loss']):.6g}" if r.get("stop_loss") else "-"
        tp = f"{float(r['take_profit']):.6g}" if r.get("take_profit") else "-"
        if ex:
            L.append(f"| {fmt(r['ts'])} | {r['symbol']} | {yon} | {r.get('leverage') or 1}x | {r['price']:.6g} | {sl} | {tp} | "
                     f"{fmt(ex['ts'])} | {ex['exit_price']:.6g} | {ex['reason']} | {ex['margin_return_pct']:+.1f}% |")
        else:
            L.append(f"| {fmt(r['ts'])} | {r['symbol']} | {yon} | {r.get('leverage') or 1}x | {r['price']:.6g} | {sl} | {tp} | "
                     f"açık | - | - | - |")
    return L


def pct(a, b):
    return f"%{100 * a / b:.0f}" if b else "-"


def build(signals, fetch, horizon_h, now, exits=None):
    exits = exits or {}
    rows = []
    for s in signals:
        ex = exits.get(s.get("id"))
        if ex:  # canlı takipte kapanmış pozisyon: gerçek çıkış kaydını kullan
            m = ex["price_move_pct"] / 100
            rows.append(dict(s, result="DOĞRU" if m > 0 else "YANLIŞ", move=m, exit_move=m, exit=ex))
            continue
        if s.get("type") == "signal" and s["stage"] == "ONAYLANDI" and \
                now - dt.datetime.fromisoformat(s["ts"]) < dt.timedelta(hours=horizon_h):
            rows.append(dict(s, result="AÇIK", move=None, exit_move=None))
            continue
        since = int(dt.datetime.fromisoformat(s["ts"]).timestamp() * 1000)
        try:
            candles = fetch(s["symbol"], since, int(horizon_h * 4) + 1)
        except Exception as e:
            candles = []
            print(f"{s['symbol']} verisi alınamadı: {e}")
        res, move, exit_move = grade(s, candles, horizon_h, now)
        rows.append(dict(s, result=res, move=move, exit_move=exit_move))

    done = [r for r in rows if r["result"] in ("DOĞRU", "YANLIŞ")]
    ok = lambda rs: sum(r["result"] == "DOĞRU" for r in rs)

    L = [f"# Sinyal Doğruluk Raporu",
         f"Oluşturulma: {now.astimezone():%Y-%m-%d %H:%M}  |  Değerlendirme süresi: {horizon_h} saat",
         ("Takip edilen coinler: " + open("coins.txt", encoding="utf-8").read().strip()) if os.path.exists("coins.txt") else "",
         f"Toplam sinyal: {len(rows)}  |  Puanlanan: {len(done)}  |  Bekleyen/açık: "
         f"{sum(r['result'] in ('BEKLİYOR', 'AÇIK') for r in rows)}", ""]

    if done:
        L += [f"**Genel isabet: {ok(done)}/{len(done)} ({pct(ok(done), len(done))})**", ""]

        L += ["## Sinyal türüne göre", "| Tür | Doğru | Yanlış | İsabet |", "|---|---|---|---|"]
        for a in ("BUY", "SELL", "HOLD"):
            rs = [r for r in done if r["action"] == a]
            if rs:
                L.append(f"| {a} | {ok(rs)} | {len(rs) - ok(rs)} | {pct(ok(rs), len(rs))} |")

        L += ["", "## Ekip filtresi işe yaradı mı?",
              "Trader'ın AL/SAT önerileri hangi aşamada kaldı ve sonradan doğru mu çıktı:",
              "| Aşama | Doğru | Yanlış | İsabet |", "|---|---|---|---|"]
        for st in ("ONAYLANDI", "risk reddetti", "kırmızı takım veto", "yönetici iptal"):
            rs = [r for r in done if r["stage"] == st]
            if rs:
                L.append(f"| {st} | {ok(rs)} | {len(rs) - ok(rs)} | {pct(ok(rs), len(rs))} |")
        blocked = [r for r in done if r["stage"] in ("risk reddetti", "kırmızı takım veto", "yönetici iptal")]
        if blocked:
            L.append(f"\nEngellenen {len(blocked)} sinyalin {len(blocked) - ok(blocked)} tanesi gerçekten "
                     f"yanlış çıktı. Yani filtreler bu sinyallerin bu kadarında haklıydı.")

        L += ["", "## Coin bazında", "| Coin | Doğru | Yanlış | İsabet |", "|---|---|---|---|"]
        by = defaultdict(list)
        for r in done:
            by[r["symbol"]].append(r)
        for sym, rs in sorted(by.items()):
            L.append(f"| {sym} | {ok(rs)} | {len(rs) - ok(rs)} | {pct(ok(rs), len(rs))} |")

    L += leverage_section(done)
    L += live_log(rows)
    L += ["", "## Tüm sinyaller", "| Zaman | Coin | Sinyal | Kaldıraç | Fiyat | Aşama | Sonuç | Süre sonu hareket |",
          "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        t = dt.datetime.fromisoformat(r["ts"]).astimezone().strftime("%d.%m %H:%M")
        mv = f"{r['move'] * 100:+.2f}%" if r["move"] is not None else "-"
        lv = f"{r['leverage']}x" if r.get("leverage") else "-"
        L.append(f"| {t} | {r['symbol']} | {r['action']} | {lv} | {r['price']:.6g} | {r['stage']} | {r['result']} | {mv} |")
    L += ["", "_Not: Bir günlük sonuç istatistiksel olarak çok küçük bir örnektir; şansla da yüksek/düşük çıkabilir._"]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--horizon", type=float, default=4, help="Her sinyal kaç saat sonra puanlansın")
    ap.add_argument("--file", default="signals.jsonl")
    args = ap.parse_args(argv)
    with open(args.file, encoding="utf-8") as f:
        records = [json.loads(l) for l in f if l.strip()]
    signals = [r for r in records if r.get("type") != "exit"]
    exits = {r["id"]: r for r in records if r.get("type") == "exit"}
    text = build(signals, binance_fetch, args.horizon, dt.datetime.now(dt.timezone.utc), exits)
    with open("rapor.md", "w", encoding="utf-8") as f:
        f.write(text)
    print(text)
    print("\nRapor rapor.md dosyasına kaydedildi.")


if __name__ == "__main__":
    main()
