"""Kripto Ajan Botu - ana döngü.

Kullanım:
  python main.py --mock --once   # anahtarsız deneme, tek tur
  python main.py --once          # Binance testnet, tek tur
  python main.py                 # Binance testnet, sürekli (LOOP_MINUTES aralıkla)
Durdurmak için: Ctrl+C ya da proje klasöründe STOP adlı bir dosya oluştur.
"""
import argparse
import datetime as dt
import json
import os
import time

from config import CONFIG
from agents import NewsAgent, TraderAgent, RiskAgent, RedTeamAgent, SupervisorAgent

STATE_FILE = "state.json"


def log(event, data):
    os.makedirs(CONFIG.log_dir, exist_ok=True)
    rec = {"ts": dt.datetime.now().isoformat(timespec="seconds"), "event": event, "data": data}
    with open(os.path.join(CONFIG.log_dir, f"{dt.date.today()}.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {"positions": {}, "day": None, "day_start_equity": None}


def save_state(s):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=2)


def equity(ex, state, market):
    total = ex.balance_usdt()
    for sym, p in state["positions"].items():
        total += p["amount"] * market.get(sym, {}).get("price", p["entry"])
    return total


def manage_open_positions(ex, state, market):
    """Stop-loss ve kâr-al seviyelerini her turda kod kontrol eder (LLM'e bırakılmaz)."""
    for sym, p in list(state["positions"].items()):
        price = market.get(sym, {}).get("price")
        if price is None:
            continue
        reason = "STOP-LOSS" if price <= p["stop_loss"] else "KÂR-AL" if price >= p["take_profit"] else None
        if reason:
            ex.market_sell(sym, p["amount"])
            pnl = (price - p["entry"]) * p["amount"]
            print(f"  [{reason}] {sym} satıldı @ {price:.2f}  K/Z: {pnl:+.2f} USDT")
            log("exit", {"symbol": sym, "reason": reason, "price": price, "pnl": pnl})
            del state["positions"][sym]


def execute(ex, state, trades, balance, market):
    for d in trades:
        sym, act = d["symbol"], d["action"].upper()
        price = market[sym]["price"]
        if act == "BUY":
            usdt = balance * d["size_pct"]
            if usdt < 10:
                print(f"  {sym}: tutar çok küçük ({usdt:.2f} USDT), atlandı")
                continue
            order = ex.market_buy(sym, usdt, price)
            amount = float(order.get("amount") or order.get("filled") or usdt / price)
            state["positions"][sym] = {"entry": price, "amount": amount, "stop_loss": d["stop_loss"],
                                       "take_profit": d["take_profit"],
                                       "opened": dt.datetime.now().isoformat(timespec="seconds")}
            print(f"  [ALIM] {sym} {amount:.6f} @ {price:.2f}  SL {d['stop_loss']:.2f}  TP {d['take_profit']:.2f}")
        elif act == "SELL" and sym in state["positions"]:
            p = state["positions"].pop(sym)
            ex.market_sell(sym, p["amount"])
            print(f"  [SATIŞ] {sym} @ {price:.2f}  K/Z: {(price - p['entry']) * p['amount']:+.2f}")
        log("order", {"decision": d})


def run_cycle(ex, agents, state):
    news_a, trader_a, risk_a, red_a, boss = agents
    print(f"\n=== Tur {dt.datetime.now():%Y-%m-%d %H:%M} ===")

    market = {s: ex.market_snapshot(s) for s in CONFIG.symbols}
    today = str(dt.date.today())
    if state["day"] != today:
        state["day"], state["day_start_equity"] = today, equity(ex, state, market)
    eq = equity(ex, state, market)
    day_pnl = eq / state["day_start_equity"] - 1 if state["day_start_equity"] else 0.0
    print(f"Varlık: {eq:,.2f} USDT  (bugün {day_pnl:+.2%})")

    manage_open_positions(ex, state, market)

    print("1) Haber Ajanı çalışıyor...")
    news = news_a.run(CONFIG.symbols)
    print(f"   Piyasa havası: {news.get('market_mood')}  | şüpheli başlık: {len(news.get('suspicious', []))}")

    print("2) Trader Ajanı karar veriyor...")
    balance = ex.balance_usdt()
    decisions = trader_a.run(market, news, state["positions"], balance)
    for d in decisions:
        print(f"   {d.get('symbol')}: {d.get('action')}  ({d.get('reasoning', '')})")

    print("3) Risk Ajanı kontrol ediyor...")
    risk = risk_a.run(decisions, market, state["positions"], day_pnl)
    for r in risk["rejected"]:
        print(f"   REDDEDİLDİ {r.get('symbol')}: {r.get('risk_note')}")

    print("4) Kırmızı Takım açık arıyor...")
    red = red_a.run(news, decisions, risk, market)
    for f in red["findings"]:
        print(f"   [{f.get('severity')}] {f.get('symbol')} / {f.get('agent')}: {f.get('issue')}")
    if red["veto_symbols"]:
        print(f"   VETO: {', '.join(red['veto_symbols'])}")

    print("5) Yönetici son kararı veriyor...")
    final = boss.decide(news, risk, red)
    print(f"   {final['report']}")
    execute(ex, state, final["execute"], balance, market)

    log("cycle", {"market": market, "news": news, "decisions": decisions,
                  "risk": risk, "red_team": red, "final": final, "equity": eq})
    save_state(state)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mock", action="store_true", help="Sahte borsa + sahte LLM ile dene")
    ap.add_argument("--once", action="store_true", help="Tek tur çalış ve çık")
    args = ap.parse_args()

    if args.mock:
        from mocks import MockExchange, MockLLM
        ex = MockExchange()
        llm = MockLLM(ex)
        global STATE_FILE
        STATE_FILE = "state_mock.json"
    else:
        from exchange import Exchange
        from llm import LLM
        if not (CONFIG.anthropic_api_key and CONFIG.binance_api_key):
            raise SystemExit(".env dosyasında ANTHROPIC_API_KEY ve BINANCE_TESTNET_* anahtarları eksik.")
        ex, llm = Exchange(), LLM(CONFIG.anthropic_api_key, CONFIG.model)

    agents = (NewsAgent(llm, CONFIG.max_news_age_hours), TraderAgent(llm),
              RiskAgent(llm, CONFIG), RedTeamAgent(llm), SupervisorAgent(llm))
    if args.mock:  # mock modda internetten haber çekme
        agents[0].fetch_headlines = lambda: [{"source": "mock", "title": "BTC ETF inflows rise", "age_h": 1}]

    # Sahte borsa her çalıştırmada sıfırdan başladığı için mock modda durum da sıfırdan başlar
    state = {"positions": {}, "day": None, "day_start_equity": None} if args.mock else load_state()
    while True:
        if os.path.exists(CONFIG.kill_switch_file):
            print("STOP dosyası bulundu, bot durduruldu.")
            break
        try:
            run_cycle(ex, agents, state)
        except Exception as e:  # bir tur hata verirse işlem yapmadan bir sonrakini bekle
            print(f"!! Tur hatası, bu turda işlem yapılmadı: {e}")
            log("error", {"error": repr(e)})
        if args.once:
            break
        time.sleep(CONFIG.loop_minutes * 60)


if __name__ == "__main__":
    main()
