"""2) TRADER AJANI: Piyasa verisi + haber özetiyle AL / SAT / BEKLE önerir."""
import json

SYSTEM = """Sen disiplinli bir spot kripto trader'ısın. Kaldıraç YOK, açığa satış YOK.
Görevin her coin için tek bir öneri vermek: BUY, SELL (sadece elde pozisyon varsa) veya HOLD.
Emin değilsen HOLD de; işlem yapmamak da bir karardır.
BUY için zorunlu: entry, stop_loss (entry'nin altında), take_profit (entry'nin üstünde),
size_pct (bakiyenin yüzdesi, 0-1 arası), confidence (0-1), reasoning (Türkçe, 1-3 cümle).
JSON şeması:
{"decisions": [{"symbol": "BTC/USDT", "action": "BUY|SELL|HOLD", "entry": 0, "stop_loss": 0,
 "take_profit": 0, "size_pct": 0.05, "confidence": 0.7, "reasoning": "..."}]}"""


class TraderAgent:
    name = "Trader Ajanı"

    SIGNAL_NOTE = """
SİNYAL MODU: Gerçek işlem açılmıyor, verdiğin sinyaller sonradan gerçek fiyatlarla puanlanacak.
BUY = önümüzdeki saatlerde yükseliş bekliyorsun (stop_loss < entry < take_profit).
SELL = önümüzdeki saatlerde düşüş bekliyorsun; elde pozisyon gerekmez (take_profit < entry < stop_loss).
HOLD = belirgin bir hareket beklemiyorsun.
Sinyaller vadeli işlem (kaldıraçlı) için sanal olarak değerlendirilecek: BUY/SELL için "leverage" (15-30) öner; "size_pct" kasadaki boş paranın ne kadarını kullanmak istediğin (0-1).
Risk Ajanı kaldıracı, stop'ta teminatın en fazla %30'u kaybedilecek şekilde düşürebilir."""

    def __init__(self, llm, signal_mode=False):
        self.llm = llm
        self.system = SYSTEM + (self.SIGNAL_NOTE if signal_mode else "")

    def run(self, market, news, positions, balance):
        user = (
            f"USDT bakiye: {balance:.2f}\n"
            f"Açık pozisyonlar: {json.dumps(positions, ensure_ascii=False)}\n"
            f"Piyasa göstergeleri: {json.dumps(market, ensure_ascii=False)}\n"
            f"Haber özeti (Haber Ajanı'ndan): {json.dumps(news, ensure_ascii=False)}"
        )
        return self.llm.ask_json(self.system, user).get("decisions", [])
