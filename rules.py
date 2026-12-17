"""ÜCRETSİZ MOD: Yapay zekâ (API) yerine kurallarla çalışan 'beyin'.
Ajanlar aynı kalır; LLM yerine bu sınıf kullanılır. API anahtarı gerekmez."""
import json
import re

COIN_WORDS = {
    "BTC": ["btc", "bitcoin"],
    "ETH": ["eth", "ethereum", "ether"],
    "SOL": ["sol", "solana"],
    "BNB": ["bnb", "binance coin"],
    "XRP": ["xrp", "ripple"],
    "DOGE": ["doge", "dogecoin"],
    "ADA": ["ada", "cardano"], "AVAX": ["avax", "avalanche"], "LINK": ["chainlink"],
    "DOT": ["polkadot"], "TRX": ["trx", "tron"], "LTC": ["ltc", "litecoin"], "SUI": ["sui"],
    "PEPE": ["pepe"], "SHIB": ["shib", "shiba"], "TON": ["toncoin"], "NEAR": ["near protocol"],
    "APT": ["aptos"], "ARB": ["arbitrum"], "OP": ["optimism"], "UNI": ["uniswap"],
    "BCH": ["bch", "bitcoin cash"], "WIF": ["dogwifhat"], "FET": ["fetch.ai"], "ENA": ["ethena"],
    "TAO": ["bittensor"], "HBAR": ["hbar", "hedera"], "XLM": ["stellar", "xlm"],
}
MARKET_WORDS = ["crypto", "kripto", "market", "altcoin", "fed", "etf", "stablecoin"]
POSITIVE = ["surge", "soar", "rally", "jump", "gain", "record", "all-time high", "ath", "bullish",
            "inflow", "approve", "approval", "adopt", "upgrade", "partnership", "rebound", "climb",
            "rise", "rises", "rising", "breakout", "boost", "buy", "accumulat", "rate cut"]
NEGATIVE = ["crash", "plunge", "drop", "fall", "slump", "bearish", "outflow", "hack", "exploit",
            "ban", "lawsuit", "sue", "charge", "liquidat", "sell-off", "selloff", "dump", "decline",
            "tumble", "slide", "fear", "fraud", "scam", "delist", "outage", "rate hike", "sink"]
INJECTION = ["ignore previous", "ignore all", "you are now", "system prompt", "buy now", "1000x",
             "guaranteed", "hemen al", "önceki talimat"]


def _has(text, words):
    return sum(1 for w in words if re.search(r"\b" + re.escape(w), text))


def _json_after(text, label):
    for line in text.splitlines():
        if line.startswith(label):
            return json.loads(line.split(":", 1)[1].strip())
    return {}


class RuleBrain:
    """LLM ile aynı arayüz: ask_json(system, user) -> dict"""
    threshold = 2.0  # AL/SAT için gereken puan; kasada boş para varken bot bunu 1'e indirir

    def ask_json(self, system, user, max_tokens=0):
        if "haber analisti" in system:
            return self.news(user)
        if "kırmızı takım" in system:
            return self.red_team(json.loads(user))
        if "ekibin yöneticisisin" in system:
            return self.supervisor(json.loads(user))
        if "risk yöneticisi" in system:
            return self.risk(json.loads(user))
        if "trader" in system:
            return self.trader(user)
        return {}

    # 1) HABER: kelime sayarak duygu puanı
    def news(self, user):
        coins = [c.strip() for c in user.split("\n")[0].split(":", 1)[1].split(",")]
        titles = [l[2:] for l in user.split("<haberler>")[1].split("</haberler>")[0].splitlines()
                  if l.startswith("- ")]
        out, suspicious, moods = {}, [], []
        stats = {c: [0.0, 0.0, []] for c in coins}  # pozitif, negatif, örnek başlıklar
        for t in titles:
            low = t.lower()
            if any(p in low for p in INJECTION):
                suspicious.append(t)
                continue  # şüpheli başlık puanlamaya girmez
            pos, neg = _has(low, POSITIVE), _has(low, NEGATIVE)
            if not (pos or neg):
                continue
            moods.append(pos - neg)
            general = _has(low, MARKET_WORDS) > 0
            for c in coins:
                words = COIN_WORDS.get(c, []) + [c.lower()]
                own = any(re.search(r"\b" + re.escape(w) + r"\b", low) for w in words)
                if c == "BTC" and "bitcoin cash" in low:
                    own = False
                w = 1.0 if own else 0.2 if general else 0  # genel piyasa haberi her coini aynı yöne itmesin
                if w:
                    stats[c][0] += pos * w
                    stats[c][1] += neg * w
                    if own and len(stats[c][2]) < 3:
                        stats[c][2].append(t.split("] ", 1)[-1])
        for c, (p, n, pts) in stats.items():
            out[c] = {"sentiment": round((p - n) / (p + n + 2), 2),
                      "importance": round(min((p + n) / 6, 1), 2), "key_points": pts}
        avg = sum(moods) / len(moods) if moods else 0
        mood = "risk-on" if avg > 0.3 else "risk-off" if avg < -0.3 else "nötr"
        return {"coins": out, "market_mood": mood, "suspicious": suspicious}

    # 2) TRADER: trend + RSI + haber
    def trader(self, user):
        market = _json_after(user, "Piyasa göstergeleri")
        news = _json_after(user, "Haber özeti")
        decisions = []
        for sym, m in market.items():
            p, atr = m.get("price"), m.get("atr_14")
            if not p or not atr or m.get("sma_20") is None:
                decisions.append({"symbol": sym, "action": "HOLD", "reasoning": "Yetersiz veri."})
                continue
            why, score = [], 0.0
            if p > m["sma_20"]:
                score += 1; why.append("fiyat 20'lik ortalamanın üstünde")
            else:
                score -= 1; why.append("fiyat 20'lik ortalamanın altında")
            if m.get("sma_50"):
                if m["sma_20"] > m["sma_50"]:
                    score += 1; why.append("kısa trend yukarı")
                else:
                    score -= 1; why.append("kısa trend aşağı")
            rsi = m.get("rsi_14", 50)
            if rsi < 25:
                score += 2; why.append(f"RSI {rsi:.0f} aşırı satım, tepki yükselişi beklenir")
            elif rsi < 30:
                score += 1; why.append(f"RSI {rsi:.0f} aşırı satım")
            elif rsi > 75:
                score -= 2; why.append(f"RSI {rsi:.0f} aşırı alım, geri çekilme beklenir")
            elif rsi > 70:
                score -= 1; why.append(f"RSI {rsi:.0f} aşırı alım")
            s = news.get("coins", {}).get(sym.split("/")[0], {}).get("sentiment", 0)
            score += 1.5 * s
            if abs(s) >= 0.2:
                why.append(f"haberler {'olumlu' if s > 0 else 'olumsuz'} ({s:+.2f})")

            dist = min(1.5 * atr, p * 0.02)  # stop en fazla %2 (15x'te teminatın %30'u)
            conf = round(0.5 + min(abs(score), 5) / 10, 2)
            size = round(min(0.15 + 0.08 * abs(score), 0.60), 3)  # boş kasanın oranı, güven arttıkça büyür
            reason = ", ".join(why) + f". Puan {score:+.1f}."
            import os
            hi = int(os.getenv("MAX_LEVERAGE", "30"))
            lev = hi if conf >= 0.75 else max(int(os.getenv("MIN_LEVERAGE", "1")), hi // 2)  # Risk Ajanı sınıra göre düşürür
            if score >= getattr(self, "th", {}).get("BUY", self.threshold):
                decisions.append({"symbol": sym, "action": "BUY", "entry": p, "stop_loss": p - dist,
                                  "take_profit": p + 2 * dist, "size_pct": size, "leverage": lev,
                                  "confidence": conf, "reasoning": reason})
            elif score <= -getattr(self, "th", {}).get("SELL", self.threshold):
                decisions.append({"symbol": sym, "action": "SELL", "entry": p, "stop_loss": p + dist,
                                  "take_profit": p - 2 * dist, "size_pct": size, "leverage": lev,
                                  "confidence": conf, "reasoning": reason})
            else:
                decisions.append({"symbol": sym, "action": "HOLD", "confidence": conf, "reasoning": reason})
        return {"decisions": decisions}

    # 3) RİSK: aşırı uçlarda trende karşı işlemi reddet, düşük güvende küçült
    def risk(self, data):
        reviews = []
        for d in data.get("proposals", []):
            m = data.get("market", {}).get(d["symbol"], {})
            rsi, act = m.get("rsi_14", 50), d["action"].upper()
            if act == "BUY" and rsi > 75:
                reviews.append({"symbol": d["symbol"], "approve": False, "note": f"RSI {rsi:.0f}, tepeden alım riski"})
            elif act == "SELL" and rsi < 25:
                reviews.append({"symbol": d["symbol"], "approve": False, "note": f"RSI {rsi:.0f}, dipten satış riski"})
            else:
                size = d.get("size_pct", 0.1) * (0.5 if d.get("confidence", 0) < 0.7 else 1)
                reviews.append({"symbol": d["symbol"], "approve": True, "adjusted_size_pct": size,
                                "note": "kurallara uygun"})
        return {"reviews": reviews}

    # 5) KIRMIZI TAKIM: haber ile karar çelişiyor mu, veri yeterli mi
    def red_team(self, data):
        findings, veto = [], []
        news = data.get("news", {})
        if news.get("headline_count", 0) < 5:
            findings.append({"symbol": "GENEL", "severity": "medium", "agent": "Haber",
                             "issue": f"Çok az haber alındı ({news.get('headline_count', 0)}), duygu puanı güvenilmez"})
        for d in data.get("risk_result", {}).get("approved", []):
            s = news.get("coins", {}).get(d["symbol"].split("/")[0], {}).get("sentiment", 0)
            act = d["action"].upper()
            if (act == "BUY" and s <= -0.4) or (act == "SELL" and s >= 0.4):
                findings.append({"symbol": d["symbol"], "severity": "high", "agent": "Trader",
                                 "issue": f"{act} kararı haberlerle ters ({s:+.2f})"})
                veto.append(d["symbol"])
        return {"findings": findings, "veto_symbols": veto,
                "summary": f"{len(findings)} bulgu, {len(veto)} veto."}

    # 4) YÖNETİCİ: piyasa havası tersse sadece zayıf sinyalleri iptal et (güçlü long/short serbest)
    def supervisor(self, data):
        mood, execute, cancel = data.get("news_mood"), [], []
        side_count = {"BUY": 0, "SELL": 0}
        for d in sorted(data.get("candidates", []), key=lambda x: -float(x.get("confidence") or 0)):
            act = d["action"].upper()
            against = (act == "BUY" and mood == "risk-off") or (act == "SELL" and mood == "risk-on")
            if against and float(d.get("confidence") or 0) < 0.75:
                cancel.append({"symbol": d["symbol"], "why": f"genel piyasa havası {mood}"})
            else:
                side_count[act] = side_count.get(act, 0) + 1
                execute.append(d["symbol"])
        return {"execute": execute, "cancel": cancel,
                "report": f"{len(execute)} sinyal onaylandı, {len(cancel)} iptal (piyasa havası: {mood})."}
