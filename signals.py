"""SİNYAL MODU: Gerçek Binance fiyatlarını (salt okunur, anahtar gerekmez) izler,
ajanlara AL / SAT / BEKLE sinyali ürettirir, hiçbir işlem açmaz.
Süre dolunca sinyallerin kaçının doğru çıktığını gösteren raporu otomatik hazırlar.

Kullanım:
  python signals.py                    # 24 saat, saatte bir tur, sonunda rapor
  python signals.py --hours 24 --every 60
  python signals.py --mock --hours 0   # anahtarsız tek deneme turu
Durdurmak: Ctrl+C ya da STOP dosyası. Yarıda kesersen bile: python report.py
"""
import argparse
import datetime as dt
import json
import os
import time

from config import CONFIG
from agents import NewsAgent, TraderAgent, RiskAgent, RedTeamAgent, SupervisorAgent

SIGNALS_FILE = "signals.jsonl"
VIRTUAL_BALANCE = 1000.0  # sadece boyut hesabı için sanal bakiye


class PublicMarket:
    """Gerçek Binance verisi, sadece okuma. API anahtarı istemez, emir gönderemez."""
    def market_snapshot(self, symbol):
        from exchange import indicators
        from binance_data import fetch_klines
        return indicators(fetch_klines(symbol, CONFIG.timeframe, limit=100))


def experiment_over(hours):
    """İlk sinyalden bu yana 'hours' saat geçtiyse True (bulutta saatlik çalışırken deneyi bitirmek için)."""
    if not hours or not os.path.exists(SIGNALS_FILE):
        return False
    with open(SIGNALS_FILE, encoding="utf-8") as f:
        first = f.readline().strip()
    if not first:
        return False
    t0 = dt.datetime.fromisoformat(json.loads(first)["ts"])
    return dt.datetime.now(dt.timezone.utc) - t0 > dt.timedelta(hours=hours)


def record(rec):
    with open(SIGNALS_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")


def signal_cycle(mkt, agents):
    news_a, trader_a, risk_a, red_a, boss = agents
    now = dt.datetime.now(dt.timezone.utc)
    print(f"\n=== Sinyal turu {now.astimezone():%Y-%m-%d %H:%M} ===")
    market = {s: mkt.market_snapshot(s) for s in CONFIG.symbols}
    news = news_a.run(CONFIG.symbols)
    decisions = trader_a.run(market, news, {}, VIRTUAL_BALANCE)
    risk = risk_a.run(decisions, market, {}, 0.0)
    red = red_a.run(news, decisions, risk, market)
    final = boss.decide(news, risk, red)

    approved = {d["symbol"] for d in final["execute"]}
    risk_rej = {d.get("symbol"): d.get("risk_note") for d in risk["rejected"]}
    lev_info = {d.get("symbol"): d for d in risk["approved"] + risk["rejected"] if d.get("leverage")}
    for d in decisions:
        sym = d.get("symbol")
        if sym not in market:
            continue
        act = str(d.get("action", "HOLD")).upper()
        if act == "HOLD":
            stage = "bekle"
        elif sym in approved:
            stage = "ONAYLANDI"
        elif sym in risk_rej:
            stage = "risk reddetti"
        elif sym in red["veto_symbols"]:
            stage = "kırmızı takım veto"
        else:
            stage = "yönetici iptal"
        rec = {"ts": now.isoformat(), "symbol": sym, "action": act,
               "price": market[sym]["price"], "stop_loss": d.get("stop_loss"),
               "take_profit": d.get("take_profit"), "confidence": d.get("confidence"),
               "size_pct": lev_info.get(sym, d).get("size_pct"), "stage": stage,
               "note": risk_rej.get(sym, ""), "reasoning": d.get("reasoning", ""),
               "leverage": lev_info.get(sym, {}).get("leverage"),
               "liquidation": lev_info.get(sym, {}).get("liquidation")}
        record(rec)
        lev = f"{rec['leverage']}x" if rec["leverage"] else ""
        print(f"  {sym:<10} {act:<5} {lev:<4} @ {rec['price']:<12} -> {stage}  {rec['note']}")
    print(f"  Yönetici: {final['report']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=24)
    ap.add_argument("--every", type=int, default=60, help="Kaç dakikada bir sinyal")
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--end-after", type=float, default=0,
                    help="İlk sinyalden bu kadar saat sonra yeni sinyal üretme, sadece raporu güncelle")
    args = ap.parse_args()

    if experiment_over(args.end_after):
        print(f"Deneme süresi ({args.end_after} saat) doldu; yeni sinyal yok, rapor güncelleniyor.")
        import report
        report.main([])
        return

    CONFIG.signal_mode = True
    CONFIG.max_position_pct = float(os.getenv("SIGNAL_MAX_POSITION_PCT", "0.20"))  # maks. %20

    if args.mock:
        from mocks import MockExchange, MockLLM
        mkt = MockExchange()
        llm = MockLLM(mkt)
    elif not CONFIG.anthropic_api_key:
        from rules import RuleBrain
        print("API anahtarı yok: ÜCRETSİZ kural tabanlı modda çalışılıyor.")
        mkt, llm = PublicMarket(), RuleBrain()
    else:
        from llm import LLM
        mkt, llm = PublicMarket(), LLM(CONFIG.anthropic_api_key, CONFIG.model)

    agents = (NewsAgent(llm, CONFIG.max_news_age_hours), TraderAgent(llm, signal_mode=True),
              RiskAgent(llm, CONFIG), RedTeamAgent(llm), SupervisorAgent(llm))
    if args.mock:
        agents[0].fetch_headlines = lambda: [{"source": "mock", "title": "BTC ETF inflows rise", "age_h": 1}]

    end = time.time() + args.hours * 3600
    while True:
        if os.path.exists(CONFIG.kill_switch_file):
            print("STOP dosyası bulundu, durduruldu.")
            break
        try:
            signal_cycle(mkt, agents)
        except Exception as e:
            print(f"!! Tur hatası: {e}")
        if time.time() + args.every * 60 > end:
            break
        time.sleep(args.every * 60)

    if not args.mock:
        print("\nSüre doldu, rapor hazırlanıyor...")
        import report
        report.main([])


if __name__ == "__main__":
    main()
