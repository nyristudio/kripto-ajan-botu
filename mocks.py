"""--mock modu: API anahtarı olmadan tüm döngüyü denemek için sahte borsa ve sahte LLM."""
import random


class MockExchange:
    def __init__(self):
        self.usdt = 10_000.0
        self.holdings = {}
        self.prices = {"BTC/USDT": 95_000.0, "ETH/USDT": 3_400.0, "SOL/USDT": 180.0}

    def _tick(self):
        for s in self.prices:
            self.prices[s] *= 1 + random.uniform(-0.01, 0.01)

    def market_snapshot(self, symbol):
        self._tick()
        p = self.prices.get(symbol, 100.0)
        return {"price": round(p, 2), "sma_20": round(p * 0.99, 2), "sma_50": round(p * 0.97, 2),
                "rsi_14": 55.0, "atr_14": round(p * 0.008, 2), "change_24_bars_pct": 1.2}

    def balance_usdt(self):
        return self.usdt

    def position_amount(self, symbol):
        return self.holdings.get(symbol, 0.0)

    def market_buy(self, symbol, usdt_amount, price):
        amt = usdt_amount / price
        self.usdt -= usdt_amount
        self.holdings[symbol] = self.holdings.get(symbol, 0) + amt
        return {"id": "mock-buy", "amount": amt, "average": price}

    def market_sell(self, symbol, amount):
        price = self.prices[symbol]
        self.usdt += amount * price
        self.holdings[symbol] = self.holdings.get(symbol, 0) - amount
        return {"id": "mock-sell", "amount": amount, "average": price}


class MockLLM:
    """Sistem talimatına bakıp hangi ajan olduğunu anlar ve makul sahte JSON döndürür."""
    def __init__(self, exchange):
        self.ex = exchange

    def ask_json(self, system, user, max_tokens=0):
        if "haber analisti" in system:
            return {"coins": {"BTC": {"sentiment": 0.4, "importance": 0.6, "key_points": ["ETF girişleri arttı"]},
                              "ETH": {"sentiment": 0.1, "importance": 0.3, "key_points": ["Ağ ücretleri düştü"]},
                              "SOL": {"sentiment": -0.2, "importance": 0.4, "key_points": ["Ağ kesintisi söylentisi"]}},
                    "market_mood": "risk-on", "suspicious": []}
        if "trader" in system:
            p = self.ex.prices["BTC/USDT"]
            return {"decisions": [
                {"symbol": "BTC/USDT", "action": "BUY", "entry": p, "stop_loss": p * 0.98,
                 "take_profit": p * 1.05, "size_pct": 0.2, "confidence": 0.72,
                 "reasoning": "Fiyat SMA20 üstünde, haber akışı olumlu."},
                {"symbol": "ETH/USDT", "action": "HOLD", "reasoning": "Net sinyal yok."},
                {"symbol": "SOL/USDT", "action": "BUY", "entry": self.ex.prices["SOL/USDT"],
                 "stop_loss": self.ex.prices["SOL/USDT"] * 0.90, "take_profit": self.ex.prices["SOL/USDT"] * 1.1,
                 "size_pct": 0.1, "confidence": 0.5, "reasoning": "Deneme: bu kurallara takılmalı."}]}
        if "risk yöneticisi" in system:
            return {"reviews": [{"symbol": "BTC/USDT", "approve": True, "adjusted_size_pct": 0.08,
                                 "note": "Makul, boyut biraz küçültüldü."}]}
        if "kırmızı takım" in system:
            return {"findings": [{"symbol": "BTC/USDT", "severity": "low",
                                  "issue": "Tek kaynaklı ETF haberine dayanıyor.", "agent": "Trader"}],
                    "veto_symbols": [], "summary": "Kritik açık yok."}
        if "yöneticisisin" in system:
            return {"execute": ["BTC/USDT"], "cancel": [], "report": "BTC alımı onaylandı, diğerleri beklemede."}
        return {}
