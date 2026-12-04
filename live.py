"""CANLI TAKİP MODU: Ajanlar durmadan çalışır.
- En likit 20 coini kendileri seçer (24 saatlik Binance hacmine göre).
- Her 5 dakikada bir 20 coini tarar; fırsat görünce (kârlı görünen kurulum) HEMEN sanal kaldıraçlı pozisyon açar.
- Açık pozisyonları her dakika gerçek Binance 1 dakikalık mumlarıyla izler; hedef (TP), stop (SL)
  ya da 4 saat dolunca kapatır ve tam saatini/fiyatını kaydeder. Binance grafiğinden kontrol edilebilir.
- GERÇEK İŞLEM AÇILMAZ. Her şey signals.jsonl ve rapor.md dosyalarına yazılır.

Kullanım:  python live.py --minutes 58 --end-after 24
"""
import argparse
import datetime as dt
import json
import os
import subprocess
import time

from config import CONFIG
from agents import NewsAgent, TraderAgent, RiskAgent, RedTeamAgent, SupervisorAgent
from binance_data import fetch_klines, top_usdt_symbols
import signals as S

SCAN_EVERY = 300        # 5 dakikada bir ajan turu
TRACK_EVERY = 60        # her dakika açık pozisyon kontrolü
MAX_HOLD_H = 4          # pozisyon en fazla 4 saat açık kalır
NEWS_EVERY = 900        # haberler 15 dakikada bir yenilenir
COMMIT_EVERY = 90       # ~1,5 dakikada bir sonuçları GitHub'a kaydet (anlik.md güncel kalsın)
REPORT_EVERY = 1800     # 30 dakikada bir raporu yenile
FEE = 0.0005


def now():
    return dt.datetime.now(dt.timezone.utc)


def load_records():
    if not os.path.exists(S.SIGNALS_FILE):
        return []
    with open(S.SIGNALS_FILE, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def open_positions(records):
    closed = {r["id"] for r in records if r.get("type") == "exit"}
    return {r["id"]: r for r in records
            if r.get("type") == "signal" and r["stage"] == "ONAYLANDI" and r["id"] not in closed}


START_CASH = 100.0


def margin_of(p):
    return p.get("margin_usd") or START_CASH * (p.get("size_pct") or 0.1)


def cash(records, positions):
    """Kasa: başlangıç + kapanan işlemlerin kârı; boş para = kasa - açık pozisyonlara bağlı teminat."""
    equity = START_CASH + sum(r["pnl_usd_on_100"] for r in records if r.get("type") == "exit")
    used = sum(margin_of(p) for p in positions.values())
    return equity, max(equity - used, 0.0)


def close(pos, price, reason, when):
    lev = pos.get("leverage") or 1
    move = price / pos["price"] - 1
    dmove = move if pos["action"] == "BUY" else -move
    margin = margin_of(pos)
    rec = {"type": "exit", "id": pos["id"], "ts": when.isoformat(), "symbol": pos["symbol"],
           "action": pos["action"], "exit_price": price, "reason": reason,
           "price_move_pct": round(dmove * 100, 3),
           "margin_return_pct": round((dmove - 2 * FEE) * lev * 100, 2),
           "pnl_usd_on_100": round(margin * lev * (dmove - 2 * FEE), 3)}
    S.record(rec)
    print(f"  [KAPANDI] {pos['symbol']} {pos['action']} {lev}x {reason} @ {price}  "
          f"teminat getirisi {rec['margin_return_pct']:+.1f}%")


def track(positions):
    """Açık pozisyonları 1 dakikalık mumlarla kontrol et (fitiller dahil).
    Son kontrolden (ya da girişten) bu yana kaçırılan tüm mumlara bakar; bot bir süre durmuş olsa bile doğru kapatır."""
    t = now()
    for pid, p in list(positions.items()):
        t0 = dt.datetime.fromisoformat(p["ts"])
        expiry_ms = int((t0 + dt.timedelta(hours=MAX_HOLD_H)).timestamp() * 1000)
        since = p.get("_checked", int(t0.timestamp() * 1000))
        try:
            cs = fetch_klines(p["symbol"], "1m", limit=1000, since_ms=since)
        except Exception as e:
            print(f"  {p['symbol']} izlenemedi: {e}")
            continue
        sl, tp, buy = float(p["stop_loss"]), float(p["take_profit"]), p["action"] == "BUY"
        done = False
        for ts, o, h, l, c, v in cs:
            if ts < int(t0.timestamp() * 1000):
                continue
            when = dt.datetime.fromtimestamp(ts / 1000, dt.timezone.utc)
            if ts >= expiry_ms:
                close(p, o, f"SÜRE DOLDU ({MAX_HOLD_H}s)", when); done = True; break
            hit_sl = l <= sl if buy else h >= sl
            hit_tp = h >= tp if buy else l <= tp
            if hit_sl:  # aynı mumda ikisi de olursa temkinli: stop
                close(p, sl, "STOP", when); done = True; break
            if hit_tp:
                close(p, tp, "HEDEF", when); done = True; break
        if done:
            del positions[pid]
        elif cs:
            p["_checked"] = cs[-1][0]
            p["_last"] = cs[-1][4]  # anlık fiyat  # son tamamlanmamış mumu bir sonraki kontrolde tekrar okur


def scan(mkt, agents, positions, recent):
    news_a, trader_a, risk_a, red_a, boss = agents
    t = now()
    busy = {p["symbol"] for p in positions.values()}
    syms = [s for s in CONFIG.symbols if s not in busy]
    market = {}
    for s in syms:
        try:
            market[s] = mkt.market_snapshot(s)
        except Exception as e:
            print(f"  {s} verisi alınamadı: {e}")
    news = news_a.run(list(market))
    pos_view = {p["symbol"]: p for p in positions.values()}
    equity, free = cash(load_records(), positions)
    if free < 1:
        print(f"  {t.astimezone():%H:%M} kasada boş para yok (kasa {equity:.2f}$), yeni pozisyon açılmıyor")
        return
    decisions = [d for d in trader_a.run(market, news, pos_view, free)
                 if str(d.get("action", "")).upper() in ("BUY", "SELL")]
    if not decisions:
        print(f"  {t.astimezone():%H:%M} tarama: {len(market)} coin, fırsat yok (havası: {news.get('market_mood')})")
        return
    risk = risk_a.run(decisions, market, pos_view, 0.0)
    red = red_a.run(news, decisions, risk, market)
    final = boss.decide(news, risk, red)
    approved = {d["symbol"]: d for d in final["execute"]}
    # Boş parayı güvene göre sırayla dağıt: her işlem kalan boş paranın size_pct kadarını alır
    margin_for, left = {}, free
    for d in sorted(final["execute"], key=lambda x: -float(x.get("confidence") or 0)):
        m = round(left * min(max(float(d.get("size_pct") or 0), 0), 1), 2)
        if m < 1:
            approved.pop(d["symbol"], None)
            continue
        margin_for[d["symbol"]] = m
        left -= m
    risk_rej = {d.get("symbol"): d.get("risk_note") for d in risk["rejected"]}
    info = {d.get("symbol"): d for d in risk["approved"] + risk["rejected"]}
    for d in decisions:
        sym, act = d["symbol"], d["action"].upper()
        if sym in approved:
            stage = "ONAYLANDI"
        elif sym in {x["symbol"] for x in final["execute"]}:
            stage = "risk reddetti"
            risk_rej[sym] = "kasada yeterli boş para kalmadı"
        elif sym in risk_rej:
            stage = "risk reddetti"
        elif sym in red["veto_symbols"]:
            stage = "kırmızı takım veto"
        else:
            stage = "yönetici iptal"
        key = (sym, act, stage)
        if stage != "ONAYLANDI" and t - recent.get(key, dt.datetime.min.replace(tzinfo=dt.timezone.utc)) < dt.timedelta(hours=1):
            continue  # aynı reddi her 5 dakikada bir tekrar yazma
        recent[key] = t
        src = approved.get(sym) or info.get(sym) or d
        rec = {"type": "signal", "id": f"{sym}-{t:%Y%m%d%H%M%S}", "ts": t.isoformat(), "symbol": sym,
               "action": act, "price": market[sym]["price"], "stop_loss": src.get("stop_loss"),
               "take_profit": src.get("take_profit"), "confidence": d.get("confidence"),
               "size_pct": src.get("size_pct"), "leverage": src.get("leverage"),
               "liquidation": src.get("liquidation"), "stage": stage,
               "margin_usd": margin_for.get(sym) if stage == "ONAYLANDI" else None,
               "note": risk_rej.get(sym, ""), "reasoning": d.get("reasoning", "")}
        S.record(rec)
        if stage == "ONAYLANDI":
            positions[rec["id"]] = rec
            rec_m = f" teminat {rec['margin_usd']:.2f}$"
        else:
            rec_m = ""
        lev = f"{rec['leverage']}x" if rec["leverage"] else ""
        print(f"  {t.astimezone():%H:%M} {sym:<11} {act:<4} {lev:<4} @ {rec['price']} -> {stage}{rec_m} {rec['note']}")


def git_save(msg):
    if os.getenv("GIT_AUTOCOMMIT") != "1":
        return
    files = [f for f in (S.SIGNALS_FILE, "rapor.md", "coins.txt", "anlik.md") if os.path.exists(f)]
    subprocess.run(["git", "add", *files])
    if subprocess.run(["git", "diff", "--cached", "--quiet"]).returncode != 0:
        subprocess.run(["git", "commit", "-qm", msg])
        subprocess.run(["git", "pull", "-q", "--rebase"])
        subprocess.run(["git", "push", "-q"])


def write_status(positions):
    """anlik.md: açık pozisyonların şu anki fiyatıyla kâr/zarar. Her dakika yazılır."""
    try:
        import anlik
        last = {p["symbol"]: p["_last"] for p in positions.values() if p.get("_last")}

        def price_of(sym):
            if sym in last:
                return last[sym]
            from binance_data import _get
            return _get("ticker/price", {"symbol": sym.replace("/", "")})["price"]
        with open("anlik.md", "w", encoding="utf-8") as f:
            f.write(anlik.build(load_records(), price_of))
    except Exception as e:
        print(f"Anlık durum yazılamadı: {e!r}")


def make_report():
    try:
        import report
        report.main([])
    except Exception as e:
        print(f"Rapor hatası: {e}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=58, help="Bu çalıştırma kaç dakika sürsün")
    ap.add_argument("--end-after", type=float, default=24, help="İlk sinyalden kaç saat sonra yeni pozisyon açılmasın")
    args = ap.parse_args()

    CONFIG.signal_mode = True
    CONFIG.timeframe = os.getenv("TIMEFRAME", "15m")
    CONFIG.max_position_pct = float(os.getenv("SIGNAL_MAX_POSITION_PCT", "0.20"))
    CONFIG.max_open_positions = int(os.getenv("SIGNAL_MAX_OPEN", "5"))
    try:
        CONFIG.symbols = top_usdt_symbols(20)
    except Exception as e:
        print(f"Coin listesi alınamadı, varsayılan liste: {e}")
    print("Takip edilen 20 coin:", ", ".join(s.split("/")[0] for s in CONFIG.symbols))
    with open("coins.txt", "w", encoding="utf-8") as f:
        f.write(", ".join(s.split("/")[0] for s in CONFIG.symbols) + "\n")
    git_save("Takip edilen coin listesi")

    if CONFIG.anthropic_api_key:
        from llm import LLM
        llm = LLM(CONFIG.anthropic_api_key, CONFIG.model)
    else:
        from rules import RuleBrain
        print("ÜCRETSİZ kural tabanlı mod.")
        llm = RuleBrain()
    news_a = NewsAgent(llm, CONFIG.max_news_age_hours)
    cache = {"t": 0, "h": []}
    raw = news_a.fetch_headlines

    def cached():
        if time.time() - cache["t"] > NEWS_EVERY:
            cache["h"], cache["t"] = raw(), time.time()
        return cache["h"]
    news_a.fetch_headlines = cached
    agents = (news_a, TraderAgent(llm, signal_mode=True), RiskAgent(llm, CONFIG),
              RedTeamAgent(llm), SupervisorAgent(llm))
    mkt = S.PublicMarket()

    positions = open_positions(load_records())
    print(f"Açık sanal pozisyon: {len(positions)}")
    recent = {}
    end = time.time() + args.minutes * 60
    last = {"scan": 0, "commit": time.time(), "report": 0}
    while time.time() < end and not os.path.exists(CONFIG.kill_switch_file):
        try:
            track(positions)
            if time.time() - last["scan"] >= SCAN_EVERY:
                last["scan"] = time.time()
                if S.experiment_over(args.end_after):
                    if not positions:
                        print("  Deneme süresi doldu ve açık pozisyon kalmadı: deneme bitti.")
                        open(".bitti", "w").close()
                        break
                    print("  24 saat doldu: yeni pozisyon açılmıyor, açıklar izleniyor.")
                else:
                    scan(mkt, agents, positions, recent)
            write_status(positions)
            if time.time() - last["report"] >= REPORT_EVERY:
                last["report"] = time.time(); make_report()
            if time.time() - last["commit"] >= COMMIT_EVERY:
                last["commit"] = time.time(); git_save(f"Canlı takip {now():%Y-%m-%dT%H:%MZ}")
        except Exception as e:
            print(f"!! Hata (devam ediliyor): {e!r}")
        time.sleep(TRACK_EVERY)
    make_report()
    git_save(f"Canlı takip {now():%Y-%m-%dT%H:%MZ}")


if __name__ == "__main__":
    main()
