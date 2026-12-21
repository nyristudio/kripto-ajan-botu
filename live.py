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
import committee
from collections import deque

PFX = os.getenv("FILE_PREFIX", "")          # demo botu kendi dosyalarına yazar (demo_*.md)
DEMO = os.getenv("DEMO_EXEC", "0") == "1"   # kararları Binance demo hesabında uygula
MIRROR = os.getenv("MIRROR_DEMO", "0") == "1"  # ana botun işlemlerini demo hesapta aynala
COMMITTEE = os.getenv("COMMITTEE", "1") == "1"  # kâr koruma / zarar kes komitesi
CASH_LIMITS = {"per_trade": float("inf")}
LAST_SENT = {}                 # son taramadaki haber duygu puanları
DEBATES = deque(maxlen=40)     # son komite tartışmaları (tartisma.md)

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


START_CASH = float(os.getenv("START_CASH", "100"))


def margin_of(p):
    return p.get("margin_usd") or START_CASH * (p.get("size_pct") or 0.1)


def cash(records, positions):
    """Kasa: başlangıç + kapanan işlemlerin kârı; boş para = kasa - açık pozisyonlara bağlı teminat."""
    equity = START_CASH + sum(r["pnl_usd_on_100"] for r in records if r.get("type") == "exit")
    used = sum(margin_of(p) for p in positions.values())
    exposure = float(os.getenv("MAX_EXPOSURE", "1.0"))  # kasanın en fazla bu oranı pozisyonlarda
    per_trade = float(os.getenv("MAX_PER_TRADE", "1.0"))  # tek işleme kasanın en fazla bu oranı
    CASH_LIMITS["per_trade"] = equity * per_trade
    return equity, max(equity * exposure - used, 0.0)


def close(pos, price, reason, when):
    if DEMO:
        try:
            import demo_exec
            fill, _ = demo_exec.close_position(pos) or (None, None)
            if fill:
                price = fill  # demo hesaptaki gerçek dolum fiyatı
        except Exception as e:
            print(f"  !! Demo kapanış hatası {pos['symbol']}: {e}")
    if MIRROR:
        import mirror
        mirror.closed(pos["id"], reason)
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
    """Açık pozisyonları 1 dakikalık mumlarla kontrol et.
    - Kaçırılan tüm mumlarda sert stop ve 4 saat sınırı kontrol edilir (bot durmuş olsa bile).
    - Hedef beklenmez: komite her dakika 'devam mı kapat mı' tartışır. Kapanan sayısını döndürür."""
    t = now()
    closed = 0
    for pid, p in list(positions.items()):
        t0 = dt.datetime.fromisoformat(p["ts"])
        expiry_ms = int((t0 + dt.timedelta(hours=MAX_HOLD_H)).timestamp() * 1000)
        since = p.get("_checked", int(t0.timestamp() * 1000))
        try:
            cs = fetch_klines(p["symbol"], "1m", limit=1000, since_ms=since)
        except Exception as e:
            print(f"  {p['symbol']} izlenemedi: {e}")
            continue
        sl, buy = float(p["stop_loss"]), p["action"] == "BUY"
        tp = float(p["take_profit"])
        done = False
        for ts, o, h, l, c, v in cs:
            if ts < int(t0.timestamp() * 1000):
                continue
            when = dt.datetime.fromtimestamp(ts / 1000, dt.timezone.utc)
            if ts >= expiry_ms:
                close(p, o, f"SÜRE DOLDU ({MAX_HOLD_H}s)", when); done = True; break
            if (l <= sl if buy else h >= sl):  # sert stop güvenlik için yerinde
                close(p, sl, "STOP", when); done = True; break
            if not COMMITTEE and (h >= tp if buy else l <= tp):  # komite kapalıyken hedefte kapat
                close(p, tp, "HEDEF", when); done = True; break
            p["_peak"] = max(p.get("_peak", -999.0), committee.margin_ret(p, c))
        if done:
            del positions[pid]
            closed += 1
            continue
        if cs:
            p["_checked"] = cs[-1][0]  # son tamamlanmamış mumu bir sonraki kontrolde tekrar okur
            p["_last"] = cs[-1][4]     # anlık fiyat
        if not COMMITTEE:
            continue
        try:
            recent = fetch_klines(p["symbol"], "1m", limit=30)
        except Exception:
            continue
        if not recent:
            continue
        held = (t - t0).total_seconds() / 60
        shut, why, msgs = committee.review(p, recent, LAST_SENT.get(p["symbol"].split("/")[0], 0), held)
        if msgs:
            DEBATES.appendleft({"t": t, "sym": p["symbol"], "side": p["action"], "lev": p.get("leverage"),
                                "g": committee.margin_ret(p, recent[-1][4]), "msgs": msgs, "close": shut})
        if shut:
            close(p, recent[-1][4], f"AJAN KARARI ({why})", t)
            del positions[pid]
            closed += 1
    return closed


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
    LAST_SENT.update({c: v.get("sentiment", 0) for c, v in news.get("coins", {}).items()})
    pos_view = {p["symbol"]: p for p in positions.values()}
    equity, free = cash(load_records(), positions)
    if free < 1:
        print(f"  {t.astimezone():%H:%M} kasada boş para yok (kasa {equity:.2f}$), yeni pozisyon açılmıyor")
        return
    if hasattr(trader_a.llm, "threshold"):  # boşta para çoksa daha zayıf sinyalleri de değerlendir
        weak_ok = os.getenv("WEAK_ENTRY", "1") == "1"
        base = 1.0 if (weak_ok and free >= 0.2 * equity) else 2.0
        trader_a.llm.threshold = base
        trader_a.llm.th = {"BUY": base, "SELL": base}  # yön aranmaz: sinyal ne derse o (long ya da short)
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
    margin_for = {}
    # Tek yöne kasanın en fazla SIDE_MAX kadarı (varsayılan %60)
    side_room = {s: equity * float(os.getenv("SIDE_MAX", "0.6")) -
                 sum(margin_of(p) for p in positions.values() if p["action"] == s) for s in ("BUY", "SELL")}
    picks = [d for d in sorted(final["execute"], key=lambda x: -float(x.get("confidence") or 0))
             if side_room[d["action"].upper()] >= 1]
    for d in final["execute"]:
        if d not in picks:
            approved.pop(d["symbol"], None)  # o yön dolu
    while picks and free / len(picks) < 1:   # işlem başına en az 1$ teminat
        approved.pop(picks.pop()["symbol"], None)
    wsum = sum(float(d.get("confidence") or 0.5) for d in picks)
    for d in picks:  # boş para kalmasın: tamamı güvene göre paylaştırılır
        side = d["action"].upper()
        m = round(min(free * float(d.get("confidence") or 0.5) / wsum, CASH_LIMITS["per_trade"], side_room[side]), 2)
        if m < 1:
            approved.pop(d["symbol"], None)
            continue
        side_room[side] -= m
        margin_for[d["symbol"]] = m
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
        if stage == "ONAYLANDI" and DEMO:
            try:
                import demo_exec
                qty, fill, oid = demo_exec.open_position(rec)
                rec.update(demo_qty=qty, price=fill, demo_order=oid)
            except Exception as e:
                rec.update(stage="risk reddetti", note=f"demo emri açılamadı: {e}", margin_usd=None)
                stage = "risk reddetti"
        S.record(rec)
        if stage == "ONAYLANDI":
            positions[rec["id"]] = rec
            if MIRROR:
                import mirror
                mirror.opened(rec)
            rec_m = f" teminat {rec['margin_usd']:.2f}$"
        else:
            rec_m = ""
        lev = f"{rec['leverage']}x" if rec["leverage"] else ""
        print(f"  {t.astimezone():%H:%M} {sym:<11} {act:<4} {lev:<4} @ {rec['price']} -> {stage}{rec_m} {rec['note']}")


def write_debates():
    L = ["# Komite tartışmaları", "",
         "Açık pozisyonlar her dakika tartışılır. Burada en az bir ajanın 'kapat' dediği ya da kapatılan pozisyonlar var (en yeni üstte).", ""]
    for d in DEBATES:
        yon = "LONG" if d["side"] == "BUY" else "SHORT"
        head = "KAPATILDI" if d["close"] else "açık kaldı"
        L.append(f"### {d['t'].astimezone():%H:%M} · {d['sym'].split('/')[0]} {yon} {d['lev']}x · teminat %{d['g']:+.1f} · {head}")
        L += [f"- **{who}:** {txt}" for who, txt in d["msgs"]] + [""]
    with open(PFX + "tartisma.md", "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")


def git_save(msg):
    if os.getenv("GIT_AUTOCOMMIT") != "1":
        return
    files = [f for f in (S.SIGNALS_FILE, "rapor.md", PFX + "coins.txt", PFX + "anlik.md", PFX + "tartisma.md", "demo_mirror.jsonl", "demo_anlik.md") if os.path.exists(f)]
    subprocess.run(["git", "add", *files])
    if subprocess.run(["git", "diff", "--cached", "--quiet"]).returncode != 0:
        subprocess.run(["git", "commit", "-qm", msg])
        subprocess.run(["git", "pull", "-q", "--rebase"])
        subprocess.run(["git", "push", "-q"])


TR = dt.timezone(dt.timedelta(hours=3))


def day_pnl(positions):
    """Bugünün (Türkiye saati) kâr/zararı: bugün kapanan işlemler + açık pozisyonların şu anki durumu."""
    today = now().astimezone(TR).date()
    realized = sum(r["pnl_usd_on_100"] for r in load_records() if r.get("type") == "exit"
                   and dt.datetime.fromisoformat(r["ts"]).astimezone(TR).date() == today)
    unreal = sum(margin_of(p) * (committee.margin_ret(p, p["_last"]) / 100)
                 for p in positions.values() if p.get("_last"))
    return realized + unreal


def day_guard(positions, state):
    """Günlük hedef / günlük zarar sınırı. Biri gelince bütün pozisyonları kapatır, ertesi güne kadar bekler."""
    target = float(os.getenv("DAILY_TARGET", "0"))
    limit = float(os.getenv("DAILY_STOP", "0"))
    today = now().astimezone(TR).date()
    if state.get("paused") == today:
        return True
    if not (target or limit):
        return False
    pnl = day_pnl(positions)
    reason = ("GÜNLÜK HEDEF" if target and pnl >= target else
              "GÜNLÜK ZARAR SINIRI" if limit and pnl <= -limit else None)
    if not reason:
        return False
    for pid, p in list(positions.items()):
        if p.get("_last"):
            close(p, p["_last"], reason, now())
            del positions[pid]
    state["paused"] = today
    print(f"  {reason}: bugün {pnl:+.2f}$. Yarına kadar yeni işlem yok.")
    return True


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
        text = anlik.build(load_records(), price_of)
        if DEMO:
            try:
                import demo_exec
                text = text.replace("\n- Kapanan", "\n" + demo_exec.account_line() + "\n- Kapanan", 1)
            except Exception as e:
                text += f"\nDemo hesap okunamadı: {e}\n"
        with open(PFX + "anlik.md", "w", encoding="utf-8") as f:
            f.write(text)
        if MIRROR:
            import mirror
            with open("demo_anlik.md", "w", encoding="utf-8") as f:
                f.write(mirror.status_md())
    except Exception as e:
        print(f"Anlık durum yazılamadı: {e!r}")


def make_report():
    if PFX:
        return  # ayrıntılı rapor sadece ana sanal deneme için
    try:
        import report
        report.main([])
    except Exception as e:
        print(f"Rapor hatası: {e}")


def main():
    S.SIGNALS_FILE = PFX + S.SIGNALS_FILE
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
    with open(PFX + "coins.txt", "w", encoding="utf-8") as f:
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
    if MIRROR:
        try:
            import mirror
            mirror.start(positions)
        except Exception as e:
            print(f"Ayna başlatılamadı: {e}")
    print(f"Açık sanal pozisyon: {len(positions)}")
    recent = {}
    end = time.time() + args.minutes * 60
    last = {"scan": 0, "commit": time.time(), "report": 0}
    guard = {}
    while time.time() < end and not os.path.exists(CONFIG.kill_switch_file):
        try:
            if track(positions):
                last["scan"] = 0  # pozisyon kapandı: boşalan parayla hemen yeni fırsat ara
            if DEBATES:
                write_debates()
            idle = cash(load_records(), positions)[1] >= 5
            if day_guard(positions, guard):
                pass  # günlük hedef/zarar sınırına ulaşıldı: bugün yeni işlem yok
            elif time.time() - last["scan"] >= (60 if idle else SCAN_EVERY):
                last["scan"] = time.time()
                if S.experiment_over(args.end_after):
                    if not positions:
                        print("  Deneme süresi doldu ve açık pozisyon kalmadı: deneme bitti.")
                        open(PFX + ".bitti", "w").close()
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
