"""3) RİSK AJANI: Önce SERT kurallar (kod), sonra LLM ile ikinci görüş.
Sert kurallar LLM tarafından asla esnetilemez."""
import json

SYSTEM = """Sen temkinli bir risk yöneticisisin. Sana sert kurallardan GEÇMİŞ işlem önerileri gelecek.
Her öneri için şunlara bak: göstergelerle tutarlı mı, haber yanlış yorumlanmış olabilir mi,
aşırı özgüven var mı, aynı yöne çok fazla pozisyon var mı. Gerekirse boyutu küçült (asla büyütme) ya da reddet.
JSON şeması:
{"reviews": [{"symbol": "BTC/USDT", "approve": true, "adjusted_size_pct": 0.05, "note": "..."}]}"""


class RiskAgent:
    name = "Risk Ajanı"

    def __init__(self, llm, cfg):
        self.llm = llm
        self.cfg = cfg

    def hard_check(self, d, market, positions, day_pnl_pct):
        """Kod seviyesinde kurallar. (ok, sebep, düzeltilmiş_karar) döner."""
        c = self.cfg
        a = d.get("action", "HOLD").upper()
        sym = d.get("symbol")
        if a == "HOLD":
            return True, "bekle", d
        if sym not in market:
            return False, "bilinmeyen sembol", d
        if day_pnl_pct <= -c.max_daily_loss_pct:
            return False, f"günlük kayıp limiti aşıldı ({day_pnl_pct:.2%})", d
        if a == "SELL" and not getattr(c, "signal_mode", False):
            return (True, "satış izinli", d) if sym in positions else (False, "elde pozisyon yok", d)
        if a not in ("BUY", "SELL"):
            return False, f"geçersiz aksiyon {a}", d
        if sym in positions:
            return False, "bu coinde zaten pozisyon var", d
        if len(positions) >= c.max_open_positions:
            return False, "maks. açık pozisyon sayısına ulaşıldı", d

        price = market[sym]["price"]
        try:
            sl, tp = float(d["stop_loss"]), float(d["take_profit"])
            conf = float(d.get("confidence", 0))
            size = float(d.get("size_pct", 0))
        except (KeyError, TypeError, ValueError):
            return False, "stop/hedef/boyut eksik veya bozuk", d
        long = a == "BUY"
        if long and not (0 < sl < price < tp):
            return False, "stop/hedef fiyata göre mantıksız", d
        if not long and not (0 < tp < price < sl):
            return False, "stop/hedef fiyata göre mantıksız (düşüş sinyali)", d
        if abs(price - sl) / price > c.max_stop_loss_pct:
            return False, f"stop çok uzak (> %{c.max_stop_loss_pct*100:.0f})", d
        rr = abs(tp - price) / abs(price - sl)
        if rr < c.min_risk_reward:
            return False, f"risk/ödül düşük ({rr:.2f})", d
        if conf < c.min_confidence:
            return False, f"güven düşük ({conf:.2f})", d
        d = dict(d, entry=price, size_pct=min(max(size, 0), c.max_position_pct))
        if getattr(c, "signal_mode", False):
            # Kaldıraç: stop'a değince teminat kaybı en fazla max_margin_loss_pct olacak şekilde sınırla
            stop_pct = abs(price - sl) / price
            cap = min(c.max_leverage, int(c.max_margin_loss_pct / stop_pct))
            min_lev = getattr(c, "min_leverage", 1)
            if cap < min_lev:
                return False, (f"stop çok geniş (%{stop_pct*100:.2f}): {min_lev}x'te teminat kaybı "
                               f"%{stop_pct*min_lev*100:.0f} > %{c.max_margin_loss_pct*100:.0f}"), d
            try:
                want = int(d.get("leverage") or cap)
            except (TypeError, ValueError):
                want = cap
            lev = max(min_lev, min(want, cap))
            # Tasfiye fiyatı (yaklaşık, %0.5 bakım teminatıyla); stop her zaman tasfiyeden önce gelmeli
            liq_dist = 1 / lev - 0.005
            if stop_pct >= liq_dist * 0.8:
                return False, f"{lev}x kaldıraçta stop tasfiyeye çok yakın", d
            liq = price * (1 - liq_dist) if a == "BUY" else price * (1 + liq_dist)
            d = dict(d, leverage=lev, liquidation=round(liq, 6),
                     margin_loss_at_stop_pct=round(stop_pct * lev * 100, 1))
            return True, f"geçti (R/R {rr:.2f}, {lev}x, stopta teminat kaybı %{stop_pct*lev*100:.0f})", d
        return True, f"geçti (R/R {rr:.2f})", d

    def run(self, decisions, market, positions, day_pnl_pct):
        passed, rejected = [], []
        held = dict(positions)  # aynı turda onaylananlar da sayılsın (maks. pozisyon kuralı)
        for d in sorted(decisions, key=lambda x: -float(x.get("confidence") or 0)):
            ok, why, d2 = self.hard_check(d, market, held, day_pnl_pct)
            if ok and str(d2.get("action", "")).upper() in ("BUY", "SELL"):
                held[d2["symbol"]] = d2
            (passed if ok else rejected).append(dict(d2, risk_note=why))

        trades = [d for d in passed if d.get("action", "").upper() != "HOLD"]
        if trades:
            reviews = self.llm.ask_json(SYSTEM, json.dumps(
                {"proposals": trades, "market": market, "positions": positions},
                ensure_ascii=False)).get("reviews", [])
            by_sym = {r.get("symbol"): r for r in reviews}
            final = []
            for d in trades:
                r = by_sym.get(d["symbol"])
                if not r or not r.get("approve"):
                    rejected.append(dict(d, risk_note="LLM risk incelemesi onaylamadı: "
                                         + (r or {}).get("note", "cevap yok")))
                    continue
                if d["action"].upper() == "BUY":
                    adj = float(r.get("adjusted_size_pct", d["size_pct"]))
                    d["size_pct"] = min(d["size_pct"], max(adj, 0))  # sadece küçültebilir
                d["risk_note"] += " | " + r.get("note", "")
                final.append(d)
            trades = final
        return {"approved": trades, "rejected": rejected}
