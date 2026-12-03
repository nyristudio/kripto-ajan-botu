"""4) YÖNETİCİ AJAN: Tüm ajanları sırayla çalıştırır, son kararı verir, işlemi uygular.
Yalnızca işlem İPTAL edebilir; kendisi yeni işlem ekleyemez."""
import json

SYSTEM = """Sen bu ekibin yöneticisisin. Haber, Trader, Risk ve Kırmızı Takım çıktılarını görüyorsun.
Kırmızı Takım'ın veto ettiği işlemler zaten iptal edildi. Kalan işlemler için son kararı ver.
Yalnızca İPTAL edebilirsin, yeni işlem ekleyemez ya da boyut büyütemezsin.
JSON şeması: {"execute": ["BTC/USDT"], "cancel": [{"symbol": "...", "why": "..."}], "report": "Türkçe kısa tur özeti"}"""


class SupervisorAgent:
    name = "Yönetici"

    def __init__(self, llm):
        self.llm = llm

    def decide(self, news, risk_result, red):
        candidates = [d for d in risk_result["approved"] if d["symbol"] not in red["veto_symbols"]]
        vetoed = [d["symbol"] for d in risk_result["approved"] if d["symbol"] in red["veto_symbols"]]
        if not candidates:
            return {"execute": [], "vetoed": vetoed, "cancel": [],
                    "report": "Bu turda uygulanacak işlem yok."}
        out = self.llm.ask_json(SYSTEM, json.dumps({
            "news_mood": news.get("market_mood"), "candidates": candidates,
            "red_team": red, "rejected_by_risk": risk_result["rejected"]}, ensure_ascii=False))
        allowed = {d["symbol"] for d in candidates}
        execute = [s for s in out.get("execute", []) if s in allowed]  # liste dışını görmezden gel
        return {"execute": [d for d in candidates if d["symbol"] in execute],
                "vetoed": vetoed, "cancel": out.get("cancel", []), "report": out.get("report", "")}
