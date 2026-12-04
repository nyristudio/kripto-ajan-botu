"""Bot ayarları. Gizli anahtarlar .env dosyasından okunur, koda yazılmaz."""
import os
from dataclasses import dataclass, field

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


def _f(name, default):
    return float(os.getenv(name, default))


@dataclass
class Config:
    # --- Anahtarlar ---
    anthropic_api_key: str = os.getenv("ANTHROPIC_API_KEY", "")
    binance_api_key: str = os.getenv("BINANCE_TESTNET_API_KEY", "")
    binance_secret: str = os.getenv("BINANCE_TESTNET_SECRET", "")

    # --- Model ---
    model: str = os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5")

    # --- Piyasa ---
    symbols: list = field(default_factory=lambda: os.getenv(
        "SYMBOLS", "BTC/USDT,ETH/USDT,SOL/USDT").split(","))
    timeframe: str = os.getenv("TIMEFRAME", "1h")
    loop_minutes: int = int(os.getenv("LOOP_MINUTES", "15"))

    # --- SERT risk kuralları (hiçbir ajan bunları aşamaz) ---
    max_position_pct: float = _f("MAX_POSITION_PCT", 0.10)   # tek işlemde bakiyenin en fazla %10'u
    max_open_positions: int = int(os.getenv("MAX_OPEN_POSITIONS", "3"))
    max_daily_loss_pct: float = _f("MAX_DAILY_LOSS_PCT", 0.05)  # günlük %5 kayıpta bot durur
    max_stop_loss_pct: float = _f("MAX_STOP_LOSS_PCT", 0.03)   # stop en fazla %3 uzakta olabilir
    min_risk_reward: float = _f("MIN_RISK_REWARD", 1.5)
    min_confidence: float = _f("MIN_CONFIDENCE", 0.6)
    max_news_age_hours: float = _f("MAX_NEWS_AGE_HOURS", 12)

    # --- Kaldıraç (sadece sinyal/sanal) ---
    min_leverage: int = int(os.getenv("MIN_LEVERAGE", "1"))
    max_leverage: int = int(os.getenv("MAX_LEVERAGE", "10"))
    max_margin_loss_pct: float = _f("MAX_MARGIN_LOSS_PCT", 0.20)  # stop'ta teminatın en fazla %20'si gider

    # --- Güvenlik ---
    # Bu bot SADECE testnet ile çalışır. Canlı hesabı açmak için kodu bilerek değiştirmen gerekir.
    testnet: bool = True
    kill_switch_file: str = "STOP"   # proje klasöründe STOP adlı dosya varsa bot durur
    log_dir: str = "logs"


CONFIG = Config()
