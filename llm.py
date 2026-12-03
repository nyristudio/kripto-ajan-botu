"""Claude API sarmalayıcısı. Her ajan buradan JSON cevap alır."""
import json
import re


class LLM:
    def __init__(self, api_key: str, model: str):
        import anthropic
        self.client = anthropic.Anthropic(api_key=api_key)
        self.model = model

    def ask_json(self, system: str, user: str, max_tokens: int = 1500) -> dict:
        msg = self.client.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            system=system + "\n\nCevabını SADECE geçerli bir JSON nesnesi olarak ver. Başka metin yazma.",
            messages=[{"role": "user", "content": user}],
        )
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        return parse_json(text)


def parse_json(text: str) -> dict:
    """Model JSON'u kod bloğuna sarsa bile ayıkla. Bozuksa hata ver (sessizce yutma)."""
    text = text.strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError(f"LLM JSON döndürmedi: {text[:200]}")
    return json.loads(m.group(0))
