"""
Application configuration settings
"""
import json
import os
from datetime import date
from typing import List, Optional, Set
from pathlib import Path

from pydantic import AliasChoices, Field, validator
from pydantic_settings import BaseSettings

# 若 Cloud Run 透過 --set-secrets 注入 APP_SECRETS（JSON 格式），
# 將其展開到 os.environ，讓 pydantic-settings 能正常讀取。
# 本機開發時 APP_SECRETS 不存在，此段為 no-op。
_app_secrets_raw = os.environ.get("APP_SECRETS")
if _app_secrets_raw:
    import json as _json
    for _k, _v in _json.loads(_app_secrets_raw).items():
        os.environ.setdefault(_k, str(_v))

# Get project root directory
PROJECT_ROOT = Path(__file__).parent.parent

class DatabaseSettings(BaseSettings):
    """Database configuration"""
    url: str = Field(default="postgresql://postgres:password@localhost:5432/tw_stock", env="DATABASE_URL")
    echo: bool = Field(default=False, env="DATABASE_ECHO")

    class Config:
        extra = 'ignore'
        env_prefix = "DATABASE_"

class RedisSettings(BaseSettings):
    """Redis configuration"""
    url: str = Field(default="redis://localhost:6379", env="REDIS_URL")
    password: Optional[str] = Field(default=None, env="REDIS_PASSWORD")
    db: int = Field(default=0, env="REDIS_DB")

    class Config:
        extra = 'ignore'
        env_prefix = "REDIS_"

class FubonAPISettings(BaseSettings):
    """Fubon API configuration for official SDK"""
    # Authentication Method 1: API Key (Recommended)
    api_key: Optional[str] = Field(default=None, env="FUBON_API_KEY")
    api_secret: Optional[str] = Field(default=None, env="FUBON_API_SECRET")

    # Authentication Method 2: Certificate File
    user_id: Optional[str] = Field(default=None, env="FUBON_USER_ID")
    password: Optional[str] = Field(default=None, env="FUBON_PASSWORD")
    cert_path: Optional[str] = Field(default=None, env="FUBON_CERT_PATH")
    cert_base64: Optional[str] = Field(default=None, env="FUBON_CERT_BASE64")  # base64 of .p12, for GCP/CI
    cert_password: Optional[str] = Field(default=None, env="FUBON_CERT_PASSWORD")

    # Environment settings
    is_simulation: bool = Field(default=True, env="FUBON_IS_SIMULATION")
    rate_limit_per_minute: int = Field(default=30, env="FUBON_RATE_LIMIT_PER_MINUTE")

    @validator('api_key', 'api_secret', 'user_id', 'password')
    def check_authentication_method(cls, v, values):
        """Ensure at least one authentication method is provided"""
        # This validation will be performed when the settings are initialized
        return v

    def has_cert_source(self) -> bool:
        """True if cert is available either as a file path or base64 string."""
        return bool(self.cert_path or self.cert_base64)

    def has_api_key_auth(self) -> bool:
        """Check if API key authentication is configured (apikey_login: user_id + api_key + cert)"""
        return bool(self.api_key and self.user_id and self.has_cert_source())

    def has_cert_auth(self) -> bool:
        """Check if certificate + password authentication is configured"""
        return bool(self.user_id and self.password and self.has_cert_source())

    class Config:
        extra = 'ignore'
        env_prefix = "FUBON_"
        env_file = str(PROJECT_ROOT / ".env")
        env_file_encoding = "utf-8"

class TelegramSettings(BaseSettings):
    """Telegram bot configuration"""
    bot_token: str = Field(default="dummy_token", env="TELEGRAM_BOT_TOKEN")
    chat_id: str = Field(default="dummy_chat_id", env="TELEGRAM_CHAT_ID")
    webhook_url: Optional[str] = Field(default=None, env="TELEGRAM_WEBHOOK_URL")
    webhook_secret: Optional[str] = Field(default=None, env="TELEGRAM_WEBHOOK_SECRET")

    class Config:
        extra = 'ignore'
        env_prefix = "TELEGRAM_"

class AppSettings(BaseSettings):
    """Application configuration"""
    name: str = Field(default="tw-stock-monitor", env="APP_NAME")
    version: str = Field(default="1.0.0", env="APP_VERSION")
    environment: str = Field(default="development", env="APP_ENV")
    debug: bool = Field(default=True, env="APP_DEBUG")
    host: str = Field(default="0.0.0.0", env="APP_HOST")
    port: int = Field(default=8000, env="APP_PORT")
    gcp_project_id: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("GCP_PROJECT_ID", "APP_GCP_PROJECT_ID"),
    )
    gcp_workflow_name: str = Field(
        default="bag-holder-run-jobs",
        validation_alias=AliasChoices("GCP_WORKFLOW_NAME", "APP_GCP_WORKFLOW_NAME"),
    )
    gcp_workflow_location: str = Field(
        default="asia-east1",
        validation_alias=AliasChoices("GCP_WORKFLOW_LOCATION", "APP_GCP_WORKFLOW_LOCATION"),
    )

    class Config:
        extra = 'ignore'
        env_prefix = "APP_"

class LoggingSettings(BaseSettings):
    """Logging configuration"""
    level: str = Field(default="INFO", env="LOG_LEVEL")
    file_path: str = Field(default="logs/app.log", env="LOG_FILE_PATH")
    max_file_size: str = Field(default="10MB", env="LOG_MAX_FILE_SIZE")
    backup_count: int = Field(default=5, env="LOG_BACKUP_COUNT")

    class Config:
        extra = 'ignore'
        env_prefix = "LOG_"

class ScannerSettings(BaseSettings):
    """Scanner configuration"""
    interval_seconds: int = Field(default=300, env="SCAN_INTERVAL_SECONDS")
    batch_size: int = Field(default=50, env="SCAN_BATCH_SIZE")
    max_concurrent: int = Field(default=10, env="SCAN_MAX_CONCURRENT")
    enabled_markets: List[str] = Field(default=["TSE", "OTC"], env="SCAN_ENABLED_MARKETS")
    show_sell_signals: bool = Field(default=False, env="SIGNALS_SHOW_SELL", description="是否在 signals 輸出顯示賣出警示（終端機與 Telegram）")

    @validator('enabled_markets', pre=True)
    def split_markets(cls, v):
        if isinstance(v, str):
            return [market.strip() for market in v.split(',')]
        return v

    class Config:
        extra = 'ignore'
        env_prefix = "SCAN_"

class IndicatorSettings(BaseSettings):
    """Technical indicators configuration"""
    ma_periods: List[int] = Field(default=[5, 10, 20, 60], env="INDICATORS_MA_PERIODS")
    rsi_period: int = Field(default=14, env="INDICATORS_RSI_PERIOD")
    macd_fast: int = Field(default=12, env="INDICATORS_MACD_FAST")
    macd_slow: int = Field(default=26, env="INDICATORS_MACD_SLOW")
    macd_signal: int = Field(default=9, env="INDICATORS_MACD_SIGNAL")
    bb_period: int = Field(default=20, env="INDICATORS_BB_PERIOD")
    bb_std_dev: float = Field(default=2.0, env="INDICATORS_BB_STD_DEV")

    @validator('ma_periods', pre=True)
    def split_ma_periods(cls, v):
        if isinstance(v, str):
            return [int(period.strip()) for period in v.split(',')]
        return v

    class Config:
        extra = 'ignore'
        env_prefix = "INDICATORS_"

class AlertSettings(BaseSettings):
    """Alert configuration"""
    enabled: bool = Field(default=True, env="ALERT_ENABLED")
    cooldown_minutes: int = Field(default=60, env="ALERT_COOLDOWN_MINUTES")
    max_per_stock_per_day: int = Field(default=5, env="ALERT_MAX_PER_STOCK_PER_DAY")
    batch_size: int = Field(default=20, env="ALERT_BATCH_SIZE")

    class Config:
        extra = 'ignore'
        env_prefix = "ALERT_"

class DataRetentionSettings(BaseSettings):
    """Data retention configuration"""
    retention_days: int = Field(default=365, env="DATA_RETENTION_DAYS")
    cleanup_interval_hours: int = Field(default=24, env="CLEANUP_INTERVAL_HOURS")
    auto_cleanup_enabled: bool = Field(default=True, env="AUTO_CLEANUP_ENABLED")

    class Config:
        extra = 'ignore'
        env_prefix = "DATA_"

class SecuritySettings(BaseSettings):
    """Security configuration"""
    secret_key: str = Field(default="dummy_secret_key", env="SECRET_KEY")
    allowed_hosts: List[str] = Field(default=["localhost", "127.0.0.1"], env="ALLOWED_HOSTS")
    cors_origins: List[str] = Field(default=["http://localhost:3000", "http://localhost:8080"], env="CORS_ORIGINS")

    @validator('allowed_hosts', 'cors_origins', pre=True)
    def split_hosts(cls, v):
        if isinstance(v, str):
            return [host.strip() for host in v.split(',') if host.strip()]
        return v

    class Config:
        extra = 'ignore'
        env_prefix = "SECURITY_"

class FuturesSettings(BaseSettings):
    """Futures monitoring configuration"""
    enabled_contracts: List[str] = Field(default=["TXF", "MXF", "MTX"], env="FUTURES_ENABLED_CONTRACTS")
    monitor_interval: int = Field(default=30, env="FUTURES_MONITOR_INTERVAL")
    max_position_size: int = Field(default=10, env="FUTURES_MAX_POSITION_SIZE")

    @validator('enabled_contracts', pre=True)
    def split_contracts(cls, v):
        if isinstance(v, str):
            return [contract.strip() for contract in v.split(',')]
        return v

    class Config:
        extra = 'ignore'
        env_prefix = "FUTURES_"

class PerformanceSettings(BaseSettings):
    """Performance optimization settings (for Mac Mini 2015)"""
    max_workers: int = Field(default=2, env="MAX_WORKERS")
    memory_limit_mb: int = Field(default=2048, env="MEMORY_LIMIT_MB")
    cpu_limit: float = Field(default=2.0, env="CPU_LIMIT")
    batch_processing_delay: float = Field(default=1.0, env="BATCH_PROCESSING_DELAY")

class DownloadSettings(BaseSettings):
    """Data download configuration"""
    batch_size: int = Field(default=200, env="DOWNLOAD_BATCH_SIZE")
    data_source: str = Field(default="yfinance", env="DOWNLOAD_DATA_SOURCE")
    # Fubon concurrent workers – mirrors yfinance batch_size (200 stocks at a time)
    fubon_max_workers: int = Field(default=200, env="DOWNLOAD_FUBON_MAX_WORKERS")
    # 缺口偵測：檢查最近 N 天內是否有多數股票缺資料的交易日，有則先以 yfinance 補抓
    gap_check_days: int = Field(default=180, env="DOWNLOAD_GAP_CHECK_DAYS")
    # 每檔 CSV 只讀檔尾此位元組數判斷近期日期（約 80 bytes/列，16KB ≈ 200 列 > 180 天）
    gap_check_tail_bytes: int = Field(default=16384, env="DOWNLOAD_GAP_CHECK_TAIL_BYTES")
    # 期交所 tick（Daily_YYYY_MM_DD.zip）保留天數；超過者在每日 download job 刪除（0 = 不清理）
    taifex_tick_retention_days: int = Field(default=180, env="DOWNLOAD_TAIFEX_TICK_RETENTION_DAYS")

    class Config:
        extra = 'ignore'
        env_prefix = "DOWNLOAD_"

class DataSettings(BaseSettings):
    """Data storage configuration"""
    stocks_path: str = Field(default="data/stocks", env="DATA_STOCKS_PATH")
    user_trades_path: str = Field(default="data/user_trades.csv", env="DATA_USER_TRADES_PATH")

    class Config:
        extra = 'ignore'
        env_prefix = "DATA_"

class StrategySettings(BaseSettings):
    """Strategy configuration for stock filtering"""
    # RSI Settings
    rsi_oversold_threshold: float = Field(default=30.0, env="STRATEGY_RSI_OVERSOLD_THRESHOLD")
    rsi_overbought_threshold: float = Field(default=70.0, env="STRATEGY_RSI_OVERBOUGHT_THRESHOLD")
    rsi_period: int = Field(default=14, env="STRATEGY_RSI_PERIOD")

    # Volume Settings
    min_volume_momentum: int = Field(default=500000, env="STRATEGY_MIN_VOLUME_MOMENTUM")
    min_volume_oversold: int = Field(default=300000, env="STRATEGY_MIN_VOLUME_OVERSOLD")
    min_volume_breakout: int = Field(default=1000000, env="STRATEGY_MIN_VOLUME_BREAKOUT")
    min_volume_value: int = Field(default=200000, env="STRATEGY_MIN_VOLUME_VALUE")
    min_volume_high: int = Field(default=2000000, env="STRATEGY_MIN_VOLUME_HIGH")

    # Price Settings
    min_price: float = Field(default=10.0, env="STRATEGY_MIN_PRICE")
    momentum_price_change: float = Field(default=3.0, env="STRATEGY_MOMENTUM_PRICE_CHANGE")
    oversold_price_change: float = Field(default=-2.0, env="STRATEGY_OVERSOLD_PRICE_CHANGE")
    value_price_change_min: float = Field(default=-5.0, env="STRATEGY_VALUE_PRICE_CHANGE_MIN")
    value_price_change_max: float = Field(default=5.0, env="STRATEGY_VALUE_PRICE_CHANGE_MAX")

    # MA Settings
    ma_periods: List[int] = Field(default=[5, 10, 20, 60], env="STRATEGY_MA_PERIODS")

    # Score Settings
    rsi_extreme_score: float = Field(default=10.0, env="STRATEGY_RSI_EXTREME_SCORE")
    high_volume_score: float = Field(default=5.0, env="STRATEGY_HIGH_VOLUME_SCORE")
    price_change_high_score: float = Field(default=8.0, env="STRATEGY_PRICE_CHANGE_HIGH_SCORE")
    price_change_mid_score: float = Field(default=5.0, env="STRATEGY_PRICE_CHANGE_MID_SCORE")

    @validator('ma_periods', pre=True)
    def split_ma_periods(cls, v):
        if isinstance(v, str):
            return [int(period.strip()) for period in v.split(',')]
        return v

    class Config:
        extra = 'ignore'
        env_prefix = "STRATEGY_"

class BacktestSettings(BaseSettings):
    """Backtest execution configuration"""

    # 排除特定 TWSE 產業類別代碼的股票
    # 31 = 生技醫療業（證交所官方產業別代碼）
    exclude_industry_codes: List[int] = Field(
        default=[31],
        env="BACKTEST_EXCLUDE_INDUSTRY_CODES",
        description="TWSE 產業類別代碼排除清單，預設排除生技醫療業 (31)",
    )

    # 產業代碼對應表路徑（相對於專案根目錄）
    industry_code_map_path: str = Field(
        default="config/industry_codes.json",
        env="BACKTEST_INDUSTRY_CODE_MAP_PATH",
    )

    # ── 停損 / 停利設定 ─────────────────────────────────────────────
    # 停利從 20% 降至 10%：Q4 2025 最高獲利僅 9.96%，20% 目標從未觸發
    take_profit_pct: float = Field(
        default=0.10,
        env="BACKTEST_TAKE_PROFIT_PCT",
        description="停利百分比（0.10 = 10%）",
    )
    # 停損維持 5%
    stop_loss_pct: float = Field(
        default=0.10,
        env="BACKTEST_STOP_LOSS_PCT",
        description="停損百分比（0.10 = 10%）",
    )
    # 追蹤停損從 5% 放寬至 10%：給趨勢更多呼吸空間，延長持倉
    trailing_stop_pct: float = Field(
        default=0.10,
        env="BACKTEST_TRAILING_STOP_PCT",
        description="追蹤停損百分比（0.10 = 10%）",
    )
    # 最長持倉從 15 天延長至 30 天：讓趨勢有足夠發展空間
    max_holding_days: int = Field(
        default=30,
        env="BACKTEST_MAX_HOLDING_DAYS",
        description="最長持倉天數",
    )

    # ── A1 獲利保護移動停利（套用至所有部位，非僅趨勢訊號）─────────────
    # 部位獲利超過 profit_threshold_pct 後，鎖定距最高點 profit_trailing_pct 的移動停利，
    # 把「曾經 +X% 後回吐」的單轉成已實現小勝 → 提升勝率而不硬砍上檔。
    # 趨勢訊號仍可由 trend_profit_* 覆寫；此處為基礎/均值回歸部位的預設保護。
    # 回測（2022-01 ~ 2026-06）顯示：對所有部位啟用反而讓勝率 -2.8pp、報酬 -4.2pp
    # （+5%鎖6% 太緊，提早砍掉會繼續上漲的單）→ 預設關閉，保留為可調基礎設施
    enable_profit_protection: bool = Field(
        default=False,
        env="BACKTEST_ENABLE_PROFIT_PROTECTION",
        description="是否對所有部位啟用獲利保護移動停利（回測顯示預設參數會降低勝率，故預設關閉）",
    )
    profit_threshold_pct: float = Field(
        default=0.05,
        env="BACKTEST_PROFIT_THRESHOLD_PCT",
        description="啟動獲利保護移動停利的獲利門檻（0.05 = 5%）",
    )
    profit_trailing_pct: float = Field(
        default=0.06,
        env="BACKTEST_PROFIT_TRAILING_PCT",
        description="獲利保護移動停利從最高點回撤百分比（0.06 = 6%）",
    )
    # ── A2 鎖倉期災難停損 ────────────────────────────────────────────
    # min_holding_days 鎖倉期內預設跳過所有停損；此參數讓「跌破 -X%」仍強制停損，
    # 避免極端輸家在鎖倉期放任 3 週。0 = 停用（維持純鎖倉行為）。
    # 回測顯示：鎖倉期 -15% 災難停損會砍掉部分後續反彈的單，勝率/報酬皆下降
    # → 預設停用（0），保留參數供需要時調整
    catastrophic_stop_pct: float = Field(
        default=0.0,
        env="BACKTEST_CATASTROPHIC_STOP_PCT",
        description="鎖倉期災難停損百分比（0.15 = 跌破 -15% 仍強制停損；0 = 停用，回測顯示開啟會降低勝率）",
    )

    # ── 進場品質過濾 ────────────────────────────────────────────────
    # RSI 最低進場門檻：確認股票具備強勁上漲動能，避免 BB 假突破
    # 回測（2024-09 ~ 2026-05）：RSI≥76 勝率 52.10%、報酬 49.14%（同日成交，有 look-ahead bias）
    # 修正 look-ahead bias 後改用前置訊號（pre-breakout），RSI 門檻調降至 60
    # 前置訊號在突破發生前進場，此時 RSI 通常在 60-70，76 門檻過濾過多有效訊號
    rsi_min_entry: float = Field(
        default=60.0,
        env="BACKTEST_RSI_MIN_ENTRY",
        description="RSI 進場最低門檻（60 = 配合前置訊號邏輯，允許動能積累中的股票進場）",
    )

    atr_stop_multiplier: float = Field(
        default=0,
        env="BACKTEST_ATR_STOP_MULTIPLIER",
        description="ATR 動態停損乘數（停損距離 = ATR × 此值），0 = 停用 ATR 停損，改用固定百分比",
    )
    scale_out_trigger_pct: float = Field(
        default=0,
        env="BACKTEST_SCALE_OUT_TRIGGER_PCT",
        description="分批出場觸發獲利門檻（如 0.10 = +10% 時賣出部分持股），0 = 停用分批出場",
    )
    scale_out_ratio: float = Field(
        default=0.5,
        env="BACKTEST_SCALE_OUT_RATIO",
        description="分批出場賣出比例（0.5 = 賣一半，捨入到整張）；觸發後剩餘部位取消固定停利、改由追蹤停損讓利潤奔跑",
    )
    resonance_min_signals: int = Field(
        default=0,
        env="BACKTEST_RESONANCE_MIN_SIGNALS",
        description="多訊號共振加碼門檻：同一股票同日 BUY 訊號數 ≥ 此值時部位加碼，0 = 停用",
    )
    resonance_size_multiplier: float = Field(
        default=1.5,
        env="BACKTEST_RESONANCE_SIZE_MULTIPLIER",
        description="多訊號共振加碼倍數（部位 = position_sizing × 此值）",
    )
    # 最小持倉天數 — trailing stop 啟動的最低門檻（日曆天）
    # 進場後前 N 天不啟動 trailing stop ratcheting，避免跳空上漲後當天回落立即出場
    # 固定停損（stop_loss_pct）仍然全程有效（保護大跌）
    min_holding_days: int = Field(
        default=21,
        env="BACKTEST_MIN_HOLDING_DAYS",
        description="最小持倉天數：進場後前 N 個日曆天封鎖所有停損出場（含固定停損、trailing stop、SELL訊號），僅允許停利",
    )
    pre_breakout_mode: bool = Field(
        default=True,
        env="BACKTEST_PRE_BREAKOUT_MODE",
        description="True = 前置突破訊號（接近但未突破）；False = 確認突破訊號（收盤已突破）",
    )
    # B1: RSI Oversold（均值回歸訊號）接刀限制
    # RSI Oversold 豁免 RSI 進場門檻，易在下跌段接刀；啟用後要求其落在上升趨勢
    # 脈絡（price > MA60 且週線 MA5 > MA20）才成立，僅承接上升趨勢中的超賣回檔。
    # 回測（2022-01 ~ 2026-06）：對交易結果為中性（RSI Oversold 在 min_confirming_signals=2
    # 與 MA 排列過濾下幾乎不會單獨成交）；預設保持 True 作為保守風險護欄，避免極端行情接刀。
    rsi_oversold_require_uptrend: bool = Field(
        default=True,
        env="BACKTEST_RSI_OVERSOLD_REQUIRE_UPTREND",
        description="RSI Oversold 需在上升趨勢脈絡（price>MA60 且週線多頭）才進場（True = 避免接刀；回測中性，保守護欄）",
    )
    enable_momentum_signal: bool = Field(
        default=False,
        env="BACKTEST_ENABLE_MOMENTUM_SIGNAL",
        description="啟用多日動能訊號（過去 N 天持續上漲）",
    )
    momentum_signal_days: int = Field(
        default=5,
        env="BACKTEST_MOMENTUM_SIGNAL_DAYS",
        description="多日動能訊號的觀察天數（default 5）",
    )
    momentum_signal_min_return: float = Field(
        default=0.03,
        env="BACKTEST_MOMENTUM_SIGNAL_MIN_RETURN",
        description="多日動能訊號的最低累積漲幅（default 3%）",
    )

    # ── TechnicalStrategy 對應參數（與 strategy.py 一致）───────────
    # Filter 1: 停用的訊號名稱（逗號分隔）
    # P1 (2026-04-08): 恢復 Golden Cross + MACD Golden Cross
    # 診斷顯示停用它們讓報酬率 -5.90%
    disabled_signals: str = Field(
        default="Donchian Breakout 2,BB Squeeze Break",
        env="BACKTEST_DISABLED_SIGNALS",
        description=(
            "停用的訊號名稱，逗號分隔（空白 = 全部啟用）。"
            "2026-06-12 LOO 歸因 + 樣本外驗證：DB2 期望值雖正但資金排擠 Donchian Breakout；"
            "BBS 佔 46% 出手量但期望值 +0.10%/PF 0.97。"
            "停用後 OOS 勝率 50.9%→55.2%、Sharpe 1.05→1.90、回撤 12.1%→5.4%、報酬持平"
        ),
    )
    # Filter 2: 個股價格需在 MA60 上方（長期上升趨勢）
    require_ma60_uptrend: bool = Field(
        default=True,
        env="BACKTEST_REQUIRE_MA60_UPTREND",
        description="進場時個股需在 MA60 上方",
    )
    # Filter 3: 進場量能確認
    # P1 (2026-04-08): 停用 Volume Confirmation（診斷顯示讓報酬率 -4.55%）
    require_volume_confirmation: bool = Field(
        default=False,
        env="BACKTEST_REQUIRE_VOLUME_CONFIRMATION",
        description="進場時需量能確認（False = 停用）",
    )
    volume_confirmation_multiplier: float = Field(
        default=1.5,
        env="BACKTEST_VOLUME_CONFIRMATION_MULTIPLIER",
        description="量能確認倍數（預設 1.5 = 當日量 > 1.5× MA20 量）",
    )
    # RSI 超買門檻（賣出訊號參考）
    rsi_overbought_threshold: float = Field(
        default=70.0,
        env="BACKTEST_RSI_OVERBOUGHT_THRESHOLD",
        description="RSI 超買門檻（70 = 出現超買訊號）",
    )
    # Filter 6: 最低成交張數門檻（流動性過濾）
    # 1 張 = 1,000 股；設 1000 = 成交量需 >= 1,000,000 股；0 = 停用
    min_volume_lots: int = Field(
        default=1000,
        env="BACKTEST_MIN_VOLUME_LOTS",
        description="最低成交張數門檻（1 張=1,000 股；0=停用）",
    )
    # Filter 15: 多訊號確認進場門檻
    # 要求同一天同一股票有 >= N 個獨立 BUY 訊號才進場，降低假突破率
    # 設 1 = 停用（任意單一訊號即可進場），設 2 = 至少兩個訊號同時觸發
    min_confirming_signals: int = Field(
        default=2,
        env="BACKTEST_MIN_CONFIRMING_SIGNALS",
        description="多訊號確認進場門檻（1=停用；2=同天需 2 個獨立 BUY 訊號）",
    )

    # ── 大盤市場環境過濾 ─────────────────────────────────────────────
    # 三層大盤篩選（任一為 False 即暫停新進場）：
    #   1. TAIEX 收盤 >= MA20（價格在長期均線上方）
    #   2. TAIEX MA5 >= MA20（短期趨勢優於長期趨勢）
    #   3. TAIEX RSI(14) >= market_regime_rsi_threshold（大盤具備上漲動能）
    # Q4 2025 策略虧損 15%，大盤卻漲 11%，根本原因是沒有偵測市場環境
    market_regime_rsi_threshold: float = Field(
        default=40.0,
        env="BACKTEST_MARKET_REGIME_RSI_THRESHOLD",
        description="大盤 RSI 進場門檻（45 = 大盤需具備基本動能）",
    )
    market_regime_check_ma5: bool = Field(
        default=True,
        env="BACKTEST_MARKET_REGIME_CHECK_MA5",
        description="是否啟用 TAIEX MA5 > MA20 趨勢對齊檢查",
    )

    # ── P3-C 市場環境分層訊號路由 ────────────────────────────────────
    # STRONG (RSI >= market_regime_strong_rsi): 允許趨勢跟蹤 + 均值回歸訊號
    # NEUTRAL (RSI < strong_rsi): 僅允許均值回歸訊號（BB Squeeze Break）
    # WEAK (市場環境過濾觸發): 暫停所有買進
    market_regime_strong_rsi: float = Field(
        default=60.0,
        env="BACKTEST_MARKET_REGIME_STRONG_RSI",
        description="TAIEX RSI 超過此值視為強勢市場（啟用趨勢訊號）",
    )
    # None / 空字串 = 該 regime 允許所有訊號
    strong_regime_signals: str = Field(
        default="",
        env="BACKTEST_STRONG_REGIME_SIGNALS",
        description="強勢市場允許的訊號（空白 = 全部）",
    )
    neutral_regime_signals: str = Field(
        default="BB Squeeze Break,RSI Oversold,Golden Cross,MACD Golden Cross",
        env="BACKTEST_NEUTRAL_REGIME_SIGNALS",
        description="中性市場允許的訊號（空白 = 全部）",
    )

    # ── P5 趨勢訊號加倍倉位 ───────────────────────────────────────────
    # STRONG 市場環境下，趨勢訊號使用 position_sizing * multiplier 的倉位
    # P6b: 移除 Golden Cross（勝率 26.1%），只保留 Donchian Breakout + MACD Golden Cross
    strong_trend_signals: str = Field(
        default="Donchian Breakout,MACD Golden Cross",
        env="BACKTEST_STRONG_TREND_SIGNALS",
        description="STRONG 市場下使用加倍倉位的趨勢訊號（逗號分隔）",
    )
    strong_trend_multiplier: float = Field(
        default=2.0,
        env="BACKTEST_STRONG_TREND_MULTIPLIER",
        description="STRONG 市場下趨勢訊號倉位乘數（2.0 = 10%，其餘信號維持 5%）",
    )

    # ── P6 趨勢訊號出場參數 ──────────────────────────────────────────
    # 趨勢訊號（Donchian Breakout / Golden Cross / MACD GC）使用較寬的停損與較長持倉
    # 讓趨勢有空間發展，而不被 3% 追蹤停損提早出場
    trend_signal_names: str = Field(
        default="Donchian Breakout,MACD Golden Cross",
        env="BACKTEST_TREND_SIGNAL_NAMES",
        description="套用趨勢出場參數的訊號名稱（逗號分隔）",
    )
    trend_stop_loss_pct: float = Field(
        default=0.15,
        env="BACKTEST_TREND_STOP_LOSS_PCT",
        description="趨勢訊號停損百分比（0.15 = 15%；寬停損讓 trailing stop 有空間發揮）",
    )
    trend_trailing_stop_pct: float = Field(
        default=0.08,
        env="BACKTEST_TREND_TRAILING_STOP_PCT",
        description="趨勢訊號追蹤停損百分比（0.08 = 8%；trend_use_trailing_stop=False 時忽略）",
    )
    # P3-B: 訊號式出場 — 趨勢倉位不使用追蹤停損，改用 MACD 死叉等訊號出場
    trend_use_trailing_stop: bool = Field(
        default=True,
        env="BACKTEST_TREND_USE_TRAILING_STOP",
        description="趨勢倉位是否啟用追蹤停損（True = 用 8% trailing；False = 改用 trend_exit_on_signals 訊號出場）",
    )
    trend_exit_on_signals: str = Field(
        default="RSI Momentum Loss,MACD Death Cross,Death Cross",
        env="BACKTEST_TREND_EXIT_ON_SIGNALS",
        description="趨勢倉位的訊號式出場觸發訊號（逗號分隔；trend_use_trailing_stop=False 時啟用）",
    )
    # P3-B/C: 獲利保護停損 — 倉位獲利超過門檻後才啟動追蹤停損，保護已獲利的部位
    trend_profit_threshold_pct: float = Field(
        default=0.05,
        env="BACKTEST_TREND_PROFIT_THRESHOLD_PCT",
        description="啟動獲利保護停損的獲利門檻（0.05 = 5%）",
    )
    trend_profit_trailing_pct: float = Field(
        default=0.06,
        env="BACKTEST_TREND_PROFIT_TRAILING_PCT",
        description="獲利保護停損從最高點回撤百分比（0.06 = 6%）",
    )
    trend_take_profit_pct: float = Field(
        default=0.40,
        env="BACKTEST_TREND_TAKE_PROFIT_PCT",
        description="趨勢訊號停利百分比（0.40 = 40%，高門檻讓趨勢跑）",
    )
    trend_max_holding_days: int = Field(
        default=60,
        env="BACKTEST_TREND_MAX_HOLDING_DAYS",
        description="趨勢訊號最長持倉天數（60 天，讓趨勢充分發展）",
    )
    donchian_period: int = Field(
        default=50,
        env="BACKTEST_DONCHIAN_PERIOD",
        description="Donchian Channel 突破回看天數（50 = 過去 50 個交易日最高，回測最佳值）",
    )
    donchian_period_2: int = Field(
        default=20,
        env="BACKTEST_DONCHIAN_PERIOD_2",
        description="第二 Donchian 週期（0 = 停用；20 = 捕捉短線突破，回測最佳值）",
    )

    # ── P4 持倉規模設定 ──────────────────────────────────────────────
    # 每筆交易佔初始資金比例（0.05 = 5%）
    # P4 (2026-04-08): 從 10% 降至 5%，允許最多 ~20 倉位同時運行，提升大盤曝險
    position_sizing: float = Field(
        default=0.05,
        env="BACKTEST_POSITION_SIZING",
        description="每筆交易佔初始資金比例（0.05 = 5%，允許最多 20 倉位同時運行）",
    )

    # ── 族群趨勢過濾 ─────────────────────────────────────────────────
    # 只保留強勢族群的買入訊號，過濾掉弱勢族群
    # 強勢族群定義：族群內超過 threshold 比例的股票收盤 > MA20
    enable_sector_trend_filter: bool = Field(
        default=True,
        env="BACKTEST_ENABLE_SECTOR_TREND_FILTER",
        description="啟用族群趨勢過濾（True = 只保留強勢族群的買入訊號）",
    )
    sector_trend_threshold: float = Field(
        default=0.5,
        env="BACKTEST_SECTOR_TREND_THRESHOLD",
        description="族群強勢門檻（0.5 = 族群內 50% 以上股票在 MA20 上方視為強勢）",
    )

    # ── 月營收門檻 ───────────────────────────────────────────────────
    # 過濾每月營收過低的股票（資料來自 TWSE / TPEX OpenAPI，當日快取）
    # 單位：百萬元（NTD million）；0 = 停用；直接在此修改數值即可
    # 1 億元 = 100 百萬元
    min_monthly_revenue_million: float = 100.0

    # 月營收年增率門檻（%）；0 = 停用；20 = 需年增率 >= 20%
    # 建議先設 0 觀察數週後再依實際分布調整
    min_revenue_yoy_pct: float = Field(
        default=0.0,
        env="BACKTEST_MIN_REVENUE_YOY_PCT",
        description="月營收年增率最低門檻（%；0=停用；設 20 表需年增率>=20%）",
    )

    # ── 處置股/注意股過濾 ────────────────────────────────────────────
    # 排除目前處於「處置」狀態的股票（資料來自富邦 API 或 TWSE 公告，當日快取）
    enable_disposal_filter: bool = Field(
        default=True,
        env="BACKTEST_ENABLE_DISPOSAL_FILTER",
        description="啟用處置股過濾（True = 排除處置中的股票）",
    )
    # 是否同時過濾注意股（比處置股寬鬆，建議觀察後決定）
    filter_attention_stocks: bool = Field(
        default=False,
        env="BACKTEST_FILTER_ATTENTION_STOCKS",
        description="是否同時過濾注意股（False = 只過濾處置股）",
    )

    # ── 法人連續買超（FinMind 歷史資料）────────────────────────────────
    # 要求外資連續買超 >= N 日，過濾掉單日偶發性買超
    # 0 = 停用；建議值 2~3（連續 2 日以上視為趨勢性買超）
    # 需要 FINMIND_API_TOKEN 且 enable_institutional_filter=True
    institutional_consecutive_min_days: int = Field(
        default=0,
        env="BACKTEST_INSTITUTIONAL_CONSECUTIVE_MIN_DAYS",
        description="外資連續買超最少天數（0=停用；需 FinMind API token）",
    )
    institutional_trust_consecutive_min_days: int = Field(
        default=0,
        env="BACKTEST_INSTITUTIONAL_TRUST_CONSECUTIVE_MIN_DAYS",
        description="投信連續買超最少天數（0=停用；需 FinMind API token）",
    )

    # ── 三大法人籌碼過濾 ─────────────────────────────────────────────
    # 只允許有法人買超的股票進入 buy list（三大法人是比散戶早的早期信號）
    # 資料來自 TWSE T86 API（僅涵蓋上市股票），上櫃股票不受限制
    enable_institutional_filter: bool = Field(
        default=False,
        env="BACKTEST_ENABLE_INSTITUTIONAL_FILTER",
        description="啟用三大法人過濾（True = 需法人買超達門檻）；建議先設 False 觀察",
    )
    # 外資單日淨買超最低股數；0 = 停用外資條件
    institutional_min_foreign_net_shares: int = Field(
        default=500_000,
        env="BACKTEST_INSTITUTIONAL_MIN_FOREIGN_NET",
        description="外資單日淨買超最低股數（500000=500張；0=停用外資條件）",
    )
    # 投信單日淨買超最低股數；0 = 停用投信條件
    institutional_min_trust_net_shares: int = Field(
        default=200_000,
        env="BACKTEST_INSTITUTIONAL_MIN_TRUST_NET",
        description="投信單日淨買超最低股數（200000=200張；0=停用投信條件）",
    )
    # True = 外資或投信任一達標即通過；False = 兩者都需達標
    institutional_require_any: bool = Field(
        default=True,
        env="BACKTEST_INSTITUTIONAL_REQUIRE_ANY",
        description="True=外資或投信任一達標通過；False=兩者都需達標",
    )

    # ── 周線趨勢確認 ─────────────────────────────────────────────────
    # 要求周線 MA5 > MA20 才允許進場（確保中期趨勢向上，過濾周線空頭中的日線假突破）
    # 1 周 = 5 個交易日，MA5 = 5週均線 ≈ 1個月；MA20 = 20週均線 ≈ 5個月
    require_weekly_trend: bool = Field(
        default=True,
        env="BACKTEST_REQUIRE_WEEKLY_TREND",
        description="True = 要求周線 MA5 > MA20 才允許進場",
    )

    # ── 同股票買入冷卻期 ──────────────────────────────────────────────
    # 同一支股票在最近 signal_cooldown_days 個交易日內已觸發過買入訊號，
    # 就自動跳過（降級為 WATCH），避免同一波上漲中反覆進場。
    # 0 = 停用；建議值 10（約 2 個交易週）
    signal_cooldown_days: int = Field(
        default=0,
        env="BACKTEST_SIGNAL_COOLDOWN_DAYS",
        description="同股票買入冷卻期（交易日數；0 = 停用）",
    )

    # ── 動能排名過濾 ─────────────────────────────────────────────────
    # 每個交易日，只允許近 N 日動能排名前 top_n 的股票發出買進訊號
    # 避免進場動能不足的股票，即使它們觸發了 BB Squeeze Break
    momentum_top_n: int = Field(
        default=30,
        env="BACKTEST_MOMENTUM_TOP_N",
        description="每日動能排名篩選，只交易前 N 名（0 = 停用；30 = 回測最佳值）",
    )
    momentum_lookback_days: int = Field(
        default=20,
        env="BACKTEST_MOMENTUM_LOOKBACK_DAYS",
        description="計算動能的回看天數（預設 20 個交易日）",
    )

    # ── Phase 1 截面因子排名 ─────────────────────────────────────────
    # 在現有規則篩選出 BUY 候選後，依截面因子分數排名，只保留前 N 名。
    # 因子：RPS 3m/6m、量能比率、法人連續買超天數。
    enable_factor_ranking: bool = Field(
        default=False,
        env="BACKTEST_ENABLE_FACTOR_RANKING",
        description="啟用截面因子排名（Phase 1；預設關閉，需 enable=True 才生效）",
    )
    factor_ranking_top_n: int = Field(
        default=15,
        env="BACKTEST_FACTOR_RANKING_TOP_N",
        description="因子排名後保留的最大 BUY 股票數（0 = 不限制）",
    )
    factor_inst_history_days: int = Field(
        default=30,
        env="BACKTEST_FACTOR_INST_HISTORY_DAYS",
        description="計算法人連續買超所需的歷史天數（自然日；預設 30）",
    )
    factor_use_inst_history: bool = Field(
        default=True,
        env="BACKTEST_FACTOR_USE_INST_HISTORY",
        description=(
            "因子排名使用真實 T86 法人歷史資料（需先執行 scripts/backfill_t86.py 回填；"
            "無快取資料時自動退回 0.5 均等填充）"
        ),
    )

    # ── 週線訊號（方向 A：擴大信號來源）─────────────────────────────
    # 對週線 OHLCV 計算 BB Squeeze Break 與 Donchian Breakout，
    # 只在每週最後一個交易日觸發，捕捉較高時間框架的突破。
    enable_weekly_signals: bool = Field(
        default=True,
        env="BACKTEST_ENABLE_WEEKLY_SIGNALS",
        description="啟用週線訊號（Weekly BB Squeeze Break、Weekly Donchian Breakout；回測驗證最佳，預設開啟）",
    )
    weekly_bb_period: int = Field(
        default=20,
        env="BACKTEST_WEEKLY_BB_PERIOD",
        description="週線 Bollinger Bands 計算週期（週數，預設 20）",
    )
    weekly_donchian_period: int = Field(
        default=5,
        env="BACKTEST_WEEKLY_DONCHIAN_PERIOD",
        description="週線 Donchian 突破計算週期（週數）。v5.29.1 grid search 5/8/10/13/15："
                    "5 在 IS 期全面最佳（勝率52.1%/報酬+31.58%/Sharpe 0.86 vs 10 的 50.9%/+26.44%/0.73），"
                    "OOS 期與 10 完全相同（無下檔風險）。還原舊值：BACKTEST_WEEKLY_DONCHIAN_PERIOD=10",
    )

    # ── 52 週高低點過濾（Minervini SEPA 條件）───────────────────────
    # 確保股票處於強勢上升趨勢中：
    #   - 現價距 52 週低點 ≥ above_52w_low_pct（防止接刀）
    #   - 現價距 52 週高點 ≤ near_52w_high_pct（靠近高點，說明趨勢強健）
    # 回測 2024-09 ~ 2026-05：near_52w_high_pct=0.35 時
    #   Total Return 51.87%（vs 基準 49.14%）、Sharpe 2.10（vs 1.98）
    require_52w_filter: bool = Field(
        default=True,
        env="BACKTEST_REQUIRE_52W_FILTER",
        description="啟用 52 週高低點過濾（Minervini SEPA 條件）",
    )
    above_52w_low_pct: float = Field(
        default=0.30,
        env="BACKTEST_ABOVE_52W_LOW_PCT",
        description="現價需距 52 週低點至少此百分比以上（0.30 = 30%）",
    )
    near_52w_high_pct: float = Field(
        default=0.35,
        env="BACKTEST_NEAR_52W_HIGH_PCT",
        description="現價距 52 週高點不超過此百分比（0.35 = 35%，回測最佳值）",
    )

    # ── 方向 2：週線收盤進場（只在每週最後交易日進場）────────────────
    # 訊號必須在週線收盤（週五或每週最後交易日）才允許進場
    # 用途：過濾日線雜訊，只順應週線方向操作
    weekly_close_only: bool = Field(
        default=False,
        env="BACKTEST_WEEKLY_CLOSE_ONLY",
        description="True = 只在每週最後交易日進場，過濾日線雜訊",
    )

    # ── 方向 3：Minervini Stage 2（技術面長期趨勢確認）────────────────
    # 要求 price > MA60 > MA120，確保股票處於 Stage 2 長期上升趨勢
    # 參考 Mark Minervini SEPA 方法（Stage 2 = 長期多頭排列）
    require_minervini_trend: bool = Field(
        default=False,
        env="BACKTEST_REQUIRE_MINERVINI_TREND",
        description="True = 要求 price > MA60 > MA120（Minervini Stage 2 長期上升趨勢）",
    )

    # ── 週線 RSI 過濾 ──────────────────────────────────────────────
    # 要求週 RSI(14) >= weekly_rsi_min 才允許進場，過濾週線動能不足的假突破
    # 週線 RSI 使用 Wilder's smoothing，與 talib RSI 相同算法
    require_weekly_rsi: bool = Field(
        default=False,
        env="BACKTEST_REQUIRE_WEEKLY_RSI",
        description="True = 要求週線 RSI(14) >= weekly_rsi_min 才允許進場",
    )
    weekly_rsi_min: float = Field(
        default=50.0,
        env="BACKTEST_WEEKLY_RSI_MIN",
        description="週線 RSI 最低門檻（50 = 多空分界，動能向上才進場）",
    )

    # ── 月營收 YoY 過濾（基本面）──────────────────────────────────
    # 進場前確認最近月營收年增率 >= revenue_yoy_min_pct，過濾業績衰退股
    # 資料來源：FinMind TaiwanStockMonthRevenue（需 FINMIND_API_TOKEN）
    require_revenue_growth: bool = Field(
        default=False,
        env="BACKTEST_REQUIRE_REVENUE_GROWTH",
        description="True = 要求最近月營收 YoY >= revenue_yoy_min_pct 才允許進場",
    )
    revenue_yoy_min_pct: float = Field(
        default=0.0,
        env="BACKTEST_REVENUE_YOY_MIN_PCT",
        description="月營收年增率最低門檻（%；0 = 只要不衰退，正成長即可）",
    )

    # ── CANSLIM EPS 年增率過濾 ──────────────────────────────────────
    # CANSLIM C 條件：最近季 EPS 年增率 ≥ 25%
    # 資料來源：FinMind TaiwanStockFinancialStatements（需 FINMIND_API_TOKEN）
    # 注意：此過濾只在 signals_scanner（即時掃描）中生效，不影響回測
    enable_eps_filter: bool = Field(
        default=False,
        env="BACKTEST_ENABLE_EPS_FILTER",
        description="啟用 CANSLIM EPS 年增率過濾（需 FINMIND_API_TOKEN）",
    )
    min_eps_yoy_pct: float = Field(
        default=25.0,
        env="BACKTEST_MIN_EPS_YOY_PCT",
        description="最近季 EPS 最低年增率門檻（%；25 = CANSLIM C 標準）",
    )

    # ── 左側（均值回歸）策略設定 ─────────────────────────────────────
    # 左側交易在股價超跌時低接，等待均值回歸獲利。預設關閉，不影響現有右側策略行為。
    enable_left_side_signals: bool = Field(
        default=True,
        env="BACKTEST_ENABLE_LEFT_SIDE_SIGNALS",
        description="啟用左側（均值回歸）策略訊號（BB Lower Touch、Volume Climax、RSI Bullish Divergence、Support Bounce）",
    )
    left_side_stop_loss_pct: float = Field(
        default=0.05,
        env="BACKTEST_LEFT_SIDE_STOP_LOSS_PCT",
        description="左側策略停損百分比（0.05 = 5%，較右側緊因接刀風險高）",
    )
    left_side_trailing_stop_pct: float = Field(
        default=0.05,
        env="BACKTEST_LEFT_SIDE_TRAILING_STOP_PCT",
        description="左側策略追蹤停損百分比（0.05 = 5%）",
    )
    left_side_take_profit_pct: float = Field(
        default=0.08,
        env="BACKTEST_LEFT_SIDE_TAKE_PROFIT_PCT",
        description="左側策略停利百分比（0.08 = 8%，目標回歸均線）",
    )
    left_side_max_holding_days: int = Field(
        default=15,
        env="BACKTEST_LEFT_SIDE_MAX_HOLDING_DAYS",
        description="左側策略最長持倉天數（較右側短，均值回歸應快速獲利）",
    )
    left_side_position_sizing: float = Field(
        default=0.03,
        env="BACKTEST_LEFT_SIDE_POSITION_SIZING",
        description="左側策略部位大小（0.03 = 3%，較右側小因接刀風險高）",
    )
    left_side_min_price: float = Field(
        default=50.0,
        env="BACKTEST_LEFT_SIDE_MIN_PRICE",
        description="左側策略最低股價門檻（回測顯示 50 元以上品質較佳）",
    )
    left_side_max_drawdown_10d_pct: float = Field(
        default=0.20,
        env="BACKTEST_LEFT_SIDE_MAX_DRAWDOWN_10D_PCT",
        description="左側策略 10 日最大跌幅限制（0.20 = 20%，超過視為自由落體不進場）",
    )
    left_side_min_confirming_signals: int = Field(
        default=2,
        env="BACKTEST_LEFT_SIDE_MIN_CONFIRMING_SIGNALS",
        description="左側策略最少確認訊號數（回測顯示 2 可大幅提升勝率與獲利因子）",
    )
    left_side_disabled_signals: str = Field(
        default="",
        env="BACKTEST_LEFT_SIDE_DISABLED_SIGNALS",
        description="左側策略停用訊號清單（逗號分隔）",
    )

    # ── VCP（波動收縮型態）訊號 ──────────────────────────────────────
    # 偵測 Volatility Contraction Pattern：
    #   1. 近 vcp_lookback 日內出現至少 2 次逐次縮小的回調
    #   2. 成交量在整理期間萎縮（10 日均量 < 30 日均量）
    # 與 BB Squeeze Break 的差異：VCP 額外要求回調結構收縮，誤報率更低
    enable_vcp: bool = Field(
        default=False,
        env="BACKTEST_ENABLE_VCP",
        description="啟用 VCP（波動收縮型態）訊號偵測",
    )
    vcp_lookback: int = Field(
        default=60,
        env="BACKTEST_VCP_LOOKBACK",
        description="VCP 偵測的回看交易日數（預設 60 ≈ 3 個月）",
    )

    # ── 族群動能排名過濾 ─────────────────────────────────────────────
    # 取代原本的「binary MA20 門檻」，改為計算各族群近期漲幅排名，
    # 只保留前 top 比例族群（預設前 20%）
    sector_use_momentum: bool = Field(
        default=False,
        env="BACKTEST_SECTOR_USE_MOMENTUM",
        description="True = 用族群漲幅排名前 N% 取代 binary MA20 門檻",
    )
    sector_momentum_lookback_days: int = Field(
        default=60,
        env="BACKTEST_SECTOR_MOMENTUM_LOOKBACK_DAYS",
        description="計算族群動能的回看天數（60 ≈ 3 個月）",
    )
    sector_top_pct: float = Field(
        default=0.20,
        env="BACKTEST_SECTOR_TOP_PCT",
        description="保留族群漲幅排名前 N 比例（0.20 = 前 20%）",
    )

    # ── 回測時間範圍 ─────────────────────────────────────────────────
    # 格式：YYYY-MM-DD；留空則預設為今天（end_date）或程式預設值（start_date）
    # 欄位名不加 backtest_ 前綴，避免與 env_prefix="BACKTEST_" 疊加成 BACKTEST_BACKTEST_*
    start_date: Optional[date] = Field(
        default=date(2022, 1, 1),
        description="回測起始日期（YYYY-MM-DD），留空使用程式預設值",
    )
    end_date: Optional[date] = Field(
        default=None,
        description="回測結束日期（YYYY-MM-DD），留空使用今天",
    )

    @validator("exclude_industry_codes", pre=True)
    def split_codes(cls, v):
        if isinstance(v, str):
            return [int(c.strip()) for c in v.split(",") if c.strip()]
        if isinstance(v, int):
            return [v]
        return v

    @validator("start_date", "end_date", pre=True)
    def parse_date(cls, v):
        """Accept YYYY-MM-DD strings; treat empty string as None."""
        if not v:
            return None
        if isinstance(v, date):
            return v
        from datetime import datetime
        return datetime.strptime(str(v).strip(), "%Y-%m-%d").date()

    def load_excluded_symbols(self, project_root: Path) -> Set[str]:
        """回傳應排除的股票代碼集合（依 exclude_industry_codes 設定）。

        讀取 industry_code_map_path 指定的 JSON，收集所有
        exclude_industry_codes 內產業別的股票代碼。
        """
        map_path = project_root / self.industry_code_map_path
        if not map_path.exists():
            return set()

        with open(map_path, encoding="utf-8") as f:
            data = json.load(f)

        excluded: Set[str] = set()
        for key, entry in data.items():
            if key.startswith("_"):
                continue
            if isinstance(entry, dict):
                code = entry.get("code")
                if code in self.exclude_industry_codes:
                    excluded.update(entry.get("stocks", []))
        return excluded

    class Config:
        extra = 'ignore'
        env_prefix = "BACKTEST_"
        env_file = str(PROJECT_ROOT / ".env")
        env_file_encoding = "utf-8"


class GoogleSheetsSettings(BaseSettings):
    """Google Sheets integration configuration"""
    # Google Sheets spreadsheet ID（從試算表 URL 取得）
    spreadsheet_id: Optional[str] = Field(default=None, validation_alias=AliasChoices("GOOGLE_SHEETS_SPREADSHEET_ID"))
    # 工作表名稱（預設：交易記錄）
    worksheet_name: str = Field(default="交易記錄", validation_alias=AliasChoices("GOOGLE_SHEETS_WORKSHEET_NAME"))
    # 未實現損益工作表名稱（Apps Script 計算即時股價）
    unrealized_pnl_worksheet_name: str = Field(default="未實現損益", validation_alias=AliasChoices("GOOGLE_SHEETS_UNREALIZED_WORKSHEET"))
    # 已實現損益工作表名稱
    realized_pnl_worksheet_name: str = Field(default="已實現損益", validation_alias=AliasChoices("GOOGLE_SHEETS_REALIZED_WORKSHEET"))
    # Service Account JSON 憑證（可直接貼整個 JSON 字串，或設為檔案路徑）
    credentials_json: Optional[str] = Field(default=None, validation_alias=AliasChoices("GOOGLE_CREDENTIALS_JSON"))
    # 或使用憑證檔案路徑
    credentials_file: Optional[str] = Field(default=None, validation_alias=AliasChoices("GOOGLE_CREDENTIALS_FILE"))
    # 是否啟用 Google Sheets 同步
    enabled: bool = Field(default=False, validation_alias=AliasChoices("GOOGLE_SHEETS_ENABLED"))

    model_config = {
        "extra": "ignore",
        "populate_by_name": True,
        "env_file": str(PROJECT_ROOT / ".env"),
        "env_file_encoding": "utf-8",
    }


class FinMindSettings(BaseSettings):
    """FinMind API 設定（歷史財務資料，供回測使用）"""
    api_token: str = Field(
        default="",
        env="FINMIND_API_TOKEN",
        description="FinMind API Token（至 finmindtrade.com 免費註冊取得，每小時 600 次請求）",
    )

    class Config:
        extra = 'ignore'
        env_prefix = "FINMIND_"
        env_file = str(PROJECT_ROOT / ".env")
        env_file_encoding = "utf-8"


class AIAnalyzerSettings(BaseSettings):
    """AI 分析器設定（支援 Claude / OpenAI / Gemini / OpenRouter）"""
    provider: str = Field(
        default="claude",
        env="AI_PROVIDER",
        description="AI 分析器 provider：claude | openai | gemini | openrouter",
    )
    # 各 provider 的 API Key（用 validation_alias 繞過 env_prefix，直接對應 .env 變數名）
    anthropic_api_key: str = Field(default="", validation_alias=AliasChoices("ANTHROPIC_API_KEY", "AI_ANTHROPIC_API_KEY"))
    openai_api_key: str = Field(default="", validation_alias=AliasChoices("OPENAI_API_KEY", "AI_OPENAI_API_KEY"))
    gemini_api_key: str = Field(default="", validation_alias=AliasChoices("GEMINI_API_KEY", "AI_GEMINI_API_KEY"))
    openrouter_api_key: str = Field(default="", validation_alias=AliasChoices("OPENROUTER_API_KEY", "AI_OPENROUTER_API_KEY"))
    # 指定模型（空字串 = 使用各 provider 預設值）
    model: str = Field(
        default="",
        env="AI_MODEL",
        description="指定模型名稱（空白 = 使用 provider 預設：claude-sonnet-4-6 / gpt-4o / gemini-2.5-flash-preview-04-17 / google/gemini-2.5-flash-preview）",
    )
    enable_signal_analysis: bool = Field(
        default=False,
        env="AI_ENABLE_SIGNAL_ANALYSIS",
        description="是否預設開啟 AI 二次過濾（建議保持 false，用 --ai-filter flag 觸發）",
    )
    max_stocks_per_batch: int = Field(
        default=50,
        env="AI_MAX_STOCKS_PER_BATCH",
        description="每批最多傳給 AI 分析的股票數",
    )
    # ── 決定性參數（降低 OpenRouter 每次建議跳動，盡力而為非保證）──────────────
    seed: int = Field(
        default=42,
        env="AI_SEED",
        description="固定 seed，OpenRouter 對支援的後端會盡力套用，降低取樣變異",
    )
    provider_order: str = Field(
        default="Anthropic",
        env="AI_PROVIDER_ORDER",
        description="鎖定 OpenRouter 後端供應商順序（逗號分隔），避免路由到不同家造成變異",
    )
    provider_allow_fallbacks: bool = Field(
        default=False,
        env="AI_PROVIDER_ALLOW_FALLBACKS",
        description="是否允許 OpenRouter 在指定供應商不可用時改用其他家（預設 False 以維持一致性）",
    )
    max_tokens: int = Field(
        default=8192,
        env="AI_MAX_TOKENS",
        description=(
            "AI 回應最大輸出 tokens。二次過濾僅回傳分類 JSON（tool call），"
            "8192 已綽綽有餘。需明確設定以避免 OpenRouter 依模型上限（如 65536）"
            "預扣額度而觸發 402（額度不足）"
        ),
    )

    def get_api_key(self) -> str:
        """根據 provider 回傳對應的 API key"""
        mapping = {
            "claude": self.anthropic_api_key,
            "openai": self.openai_api_key,
            "gemini": self.gemini_api_key,
            "openrouter": self.openrouter_api_key,
        }
        return mapping.get(self.provider.lower(), "")

    class Config:
        extra = 'ignore'
        env_prefix = "AI_"
        env_file = str(PROJECT_ROOT / ".env")
        env_file_encoding = "utf-8"


class MTXTraderSettings(BaseSettings):
    """
    MTX 微台指自動交易設定

    MTX_LIVE_ORDER=False（預設）→ 模擬下單，交易紀錄寫入 Google Sheets
    MTX_LIVE_ORDER=True           → 透過富邦 API 實際下單
    """
    # Feature toggle：是否啟用富邦 API 實際下單（預設 False = 模擬模式）
    live_order: bool = Field(
        default=False,
        validation_alias=AliasChoices("MTX_LIVE_ORDER"),
        description="True = 實際下單；False = 模擬並記錄至 Google Sheets",
    )
    # Google Sheets 模擬交易記錄頁籤名稱
    sim_worksheet_name: str = Field(
        default="微台交易紀錄",
        validation_alias=AliasChoices("MTX_SIM_WORKSHEET"),
        description="模擬交易記錄寫入的工作表名稱",
    )
    # 停損點數（日盤；2026-06 一個月模擬+回測最佳化後由 50 → 30，收緊以改善報酬:風險）
    stop_loss_pts: float = Field(
        default=30.0,
        validation_alias=AliasChoices("MTX_STOP_LOSS_PTS"),
    )
    # 獲利目標點數（由 150 → 200；改用移動停利出場，極少觸發此硬上限）
    take_profit_pts: float = Field(
        default=200.0,
        validation_alias=AliasChoices("MTX_TAKE_PROFIT_PTS"),
    )
    # 最大持倉口數
    max_lots: int = Field(
        default=3,
        validation_alias=AliasChoices("MTX_MAX_LOTS"),
    )
    # KD 死叉/黃金叉出場前需達到的最小獲利點數
    # 避免 KD 叉出場時 PnL 僅 +2pt，而停損高達 15pt
    min_profit_before_kd_exit_pts: float = Field(
        default=8.0,
        validation_alias=AliasChoices("MTX_MIN_PROFIT_BEFORE_KD_EXIT"),
        description="KD 叉出場最小獲利門檻（pts）；低於此值繼續持倉等待停損或停利",
    )
    # 是否啟用 1mKD 反交叉出場（最佳化後預設關閉，改用保本+移動停利）
    # 一個月模擬顯示 KD 閘門讓贏單於 +8~10 被砍，輸單跑到滿停損 → 報酬:風險嚴重不對稱
    enable_kd_exit: bool = Field(
        default=False,
        validation_alias=AliasChoices("MTX_ENABLE_KD_EXIT"),
        description="True = 沿用舊版 1mKD 反交叉出場；False = 關閉，改用移動停利（預設）",
    )
    # 保本停損：浮盈達此點數後將停損移至進場價（0 = 停用）
    breakeven_trigger_pts: float = Field(
        default=20.0,
        validation_alias=AliasChoices("MTX_BREAKEVEN_TRIGGER_PTS"),
        description="浮盈達此值後鎖保本，回落到 breakeven_buffer_pts 即出場（0 = 停用）",
    )
    breakeven_buffer_pts: float = Field(
        default=0.0,
        validation_alias=AliasChoices("MTX_BREAKEVEN_BUFFER_PTS"),
        description="保本觸發後，浮盈回落到此值出場（通常 0 = 進場價）",
    )
    # 移動停利：浮盈峰值達 activate 後啟動，自峰值回落 distance 即出場（0 = 停用）
    trail_activate_pts: float = Field(
        default=25.0,
        validation_alias=AliasChoices("MTX_TRAIL_ACTIVATE_PTS"),
        description="浮盈峰值達此值才啟動移動停利（0 = 停用）",
    )
    trail_distance_pts: float = Field(
        default=18.0,
        validation_alias=AliasChoices("MTX_TRAIL_DISTANCE_PTS"),
        description="自浮盈峰值回落此點數即出場",
    )
    # 日盤是否只做多（最佳化後預設 True；walk-forward 每個 fold 都選只做多）
    long_only: bool = Field(
        default=True,
        validation_alias=AliasChoices("MTX_LONG_ONLY"),
        description="日盤只做多，忽略做空訊號（回測顯示放空淨拖累，只做多 PF/勝率更佳）",
    )
    # 尾盤禁止開新倉分鐘數（距收盤 N 分鐘內不開新倉）
    late_session_no_entry_minutes: int = Field(
        default=30,
        validation_alias=AliasChoices("MTX_LATE_SESSION_NO_ENTRY_MINUTES"),
        description="距離收盤 N 分鐘內禁止開新倉（0 = 停用）",
    )
    # 5m 訊號記憶 bars（策略 C）：0 = 嚴格模式（僅交叉當根有效）
    signal_5m_memory_bars: int = Field(
        default=0,
        validation_alias=AliasChoices("MTX_SIGNAL_5M_MEMORY_BARS"),
        description="5m KD 交叉後訊號保持有效的 K 棒數（0 = 嚴格模式）",
    )
    # 夜盤專屬停損點數（None = 沿用 stop_loss_pts）
    night_stop_loss_pts: Optional[float] = Field(
        default=90.0,
        validation_alias=AliasChoices("MTX_NIGHT_STOP_LOSS_PTS"),
        description="夜盤停損點數（夜盤波動較大，最佳化後 80 → 90pts）",
    )
    # 夜盤只做多（True = 忽略所有做空訊號）
    night_long_only: bool = Field(
        default=True,
        validation_alias=AliasChoices("MTX_NIGHT_LONG_ONLY"),
        description="夜盤只做多，忽略做空訊號（回測顯示勝率更高）",
    )

    model_config = {
        "extra": "ignore",
        "populate_by_name": True,
        "env_file": str(PROJECT_ROOT / ".env"),
        "env_file_encoding": "utf-8",
    }


class MACrossSettings(BaseSettings):
    """均線穿越 60MA 篩選 + 細產業指標過濾（python main.py ma-cross）"""
    short_ma_periods: List[int] = Field(
        default=[5, 10],
        validation_alias=AliasChoices("MA_CROSS_SHORT_MA_PERIODS"),
        description="需站上 60MA 的短均線（最慢者須在 lookback_days 內由下往上穿越 60MA），例：[5, 10]",
    )
    lookback_days: int = Field(
        default=5,
        validation_alias=AliasChoices("MA_CROSS_LOOKBACK_DAYS"),
        description="最慢的短均線需在最近 N 個交易日內由下往上穿越 60MA",
    )
    ma60_slope_days: int = Field(
        default=5,
        validation_alias=AliasChoices("MA_CROSS_MA60_SLOPE_DAYS"),
        description="60MA 斜率比較區間（今日 60MA vs N 日前 60MA）",
    )
    ma60_flat_tolerance: float = Field(
        default=0.002,
        validation_alias=AliasChoices("MA_CROSS_MA60_FLAT_TOLERANCE"),
        description="60MA 區間漲幅 <= 此值視為下彎或走平（0.002 = +0.2%）",
    )
    min_volume_lots: int = Field(
        default=1000,
        validation_alias=AliasChoices("MA_CROSS_MIN_VOLUME_LOTS"),
        description="當日成交量下限（張，1 張 = 1000 股；0 = 不限）",
    )
    enable_sub_industry_filter: bool = Field(
        default=True,
        validation_alias=AliasChoices("MA_CROSS_ENABLE_SUB_INDUSTRY_FILTER"),
        description="是否只保留所屬細產業指標屬於熱門族群的股票",
    )
    sub_industry_min_trade_value: float = Field(
        default=1e10,
        validation_alias=AliasChoices("MA_CROSS_SUB_INDUSTRY_MIN_TRADE_VALUE"),
        description="細產業指標當日成交值門檻（元，1e10 = 100 億）",
    )
    sub_industry_top_n: int = Field(
        default=10,
        validation_alias=AliasChoices("MA_CROSS_SUB_INDUSTRY_TOP_N"),
        description="成交值達門檻的細產業中，取漲幅前 N 名",
    )
    sub_industry_weighting: str = Field(
        default="equal",
        validation_alias=AliasChoices("MA_CROSS_SUB_INDUSTRY_WEIGHTING"),
        description="細產業漲幅計算方式：equal（成分股等權平均）/ value（成交值加權）",
    )
    sub_industry_cache_ttl_hours: float = Field(
        default=168,
        validation_alias=AliasChoices("MA_CROSS_SUB_INDUSTRY_CACHE_TTL_HOURS"),
        description="細產業對照快取有效時數（產業價值鏈平台更新頻率低，預設 7 天）",
    )
    output_dir: str = Field(
        default="data/ma_cross",
        validation_alias=AliasChoices("MA_CROSS_OUTPUT_DIR"),
        description="篩選結果 CSV 輸出目錄",
    )
    telegram_chat_id: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("MA_CROSS_TELEGRAM_CHAT_ID"),
        description="ma-cross 結果發送的 Telegram 頻道/聊天 ID（未設定則沿用 TELEGRAM_CHAT_ID）",
    )
    telegram_max_stocks: int = Field(
        default=30,
        validation_alias=AliasChoices("MA_CROSS_TELEGRAM_MAX_STOCKS"),
        description="Telegram 訊息最多列出幾檔股票（完整清單見 CSV）",
    )
    align_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices("MA_CROSS_ALIGN_ENABLED"),
        description="同時執行「均線多頭／空頭排列」策略（5MA>=10MA>=20MA 或 5MA<=10MA<=20MA）",
    )
    align_periods: List[int] = Field(
        default=[5, 10, 20],
        validation_alias=AliasChoices("MA_CROSS_ALIGN_PERIODS"),
        description="參與排列的均線週期（由短到長）",
    )
    align_lookback_days: int = Field(
        default=1,
        validation_alias=AliasChoices("MA_CROSS_ALIGN_LOOKBACK_DAYS"),
        description="排列需在最近 N 個交易日內形成（1 = 今天才形成；0 = 不限，持續中也列出）",
    )
    align_slope_days: int = Field(
        default=1,
        validation_alias=AliasChoices("MA_CROSS_ALIGN_SLOPE_DAYS"),
        description="均線斜率比較區間：多頭 5/10/20MA 皆需高於 N 日前（上揚），空頭皆需低於 N 日前（下彎）；0 = 不看斜率",
    )
    align_apply_sub_industry_filter: bool = Field(
        default=True,
        validation_alias=AliasChoices("MA_CROSS_ALIGN_APPLY_SUB_INDUSTRY_FILTER"),
        description="均線排列結果是否也套用熱門細產業過濾（CLI --no-sub-industry-filter 時一律不套用）",
    )

    model_config = {
        "extra": "ignore",
        "populate_by_name": True,
        "env_file": str(PROJECT_ROOT / ".env"),
        "env_file_encoding": "utf-8",
    }


class MTXMAAlertSettings(BaseSettings):
    """微台分 K 均線多空排列 Telegram 通知（scripts/run_mtx_60m_alert.py）"""
    notify_on_change_intervals: List[int] = Field(
        default=[5],
        validation_alias=AliasChoices("MTX_MA_ALERT_NOTIFY_ON_CHANGE_INTERVALS"),
        description="這些 K 棒週期（分鐘）只在多排／空排「剛成立或轉向」時通知，避免每根 K 重複發送；"
                    "其餘週期（如 60K）每根成立都通知",
    )
    futopt_login_retries: int = Field(
        default=3,
        validation_alias=AliasChoices("MTX_MA_ALERT_FUTOPT_LOGIN_RETRIES"),
        description="登入帳號清單缺少期貨帳號時重新登入的次數（富邦後端偶爾只回傳證券帳號）",
    )
    position_symbol_keywords: List[str] = Field(
        default=["FITM", "TMF"],
        validation_alias=AliasChoices("MTX_MA_ALERT_POSITION_SYMBOL_KEYWORDS"),
        description="富邦部位商品代號含任一關鍵字即視為持有微台（富邦帳務 API 的微台代號為 FITM；行情代號為 TMF）",
    )
    kbar_strategy_enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices("MTX_KBAR_STRATEGY_ENABLED"),
        description="5K 排程執行 K 棒策略並發 Telegram（依富邦實際持倉：空手發進場、持倉發加碼／出場）",
    )
    kbar_long_red_min_body_pts: float = Field(
        default=500.0,
        validation_alias=AliasChoices("MTX_KBAR_LONG_RED_MIN_BODY_PTS"),
        description="長紅棒定義（60K）：收盤 - 開盤 > 此點數",
    )
    kbar_range_low_lookback: int = Field(
        default=20,
        validation_alias=AliasChoices("MTX_KBAR_RANGE_LOW_LOOKBACK"),
        description="區間低點：前 N 根 5K 的最低價",
    )
    kbar_lower_shadow_min_ratio: float = Field(
        default=0.5,
        validation_alias=AliasChoices("MTX_KBAR_LOWER_SHADOW_MIN_RATIO"),
        description="收下引線：下引線長度 / 整根振幅 >= 此比例",
    )
    kbar_shadow_confirm_bars: int = Field(
        default=5,
        validation_alias=AliasChoices("MTX_KBAR_SHADOW_CONFIRM_BARS"),
        description="破底下引線後 M 根內（含當根）站上 5/5 才進場",
    )
    kbar_long_red_hold_bars: int = Field(
        default=5,
        validation_alias=AliasChoices("MTX_KBAR_LONG_RED_HOLD_BARS"),
        description="60K 長紅棒低點守住型態的有效根數（60K 根數），超過即失效",
    )

    model_config = {
        "extra": "ignore",
        "populate_by_name": True,
        "env_file": str(PROJECT_ROOT / ".env"),
        "env_file_encoding": "utf-8",
    }


class TXFStrategy78Settings(BaseSettings):
    """台指期「回踩吞噬」策略（原策略 7、8 v7 混合版） Telegram 通知（scripts/run_txf_strategy78_alert.py）"""
    enabled: bool = Field(
        default=True,
        validation_alias=AliasChoices("TXF78_ALERT_ENABLED"),
        description="回踩吞噬策略 進出場 Telegram 通知開關（不看實際持倉，依策略自身虛擬部位）",
    )
    product: str = Field(
        default="TXF",
        validation_alias=AliasChoices("TXF78_PRODUCT"),
        description="富邦行情近月商品（策略以台指期 TX 計算）",
    )
    workbench_url: str = Field(
        default="https://txf-chart-workbench.pages.dev/data/current",
        validation_alias=AliasChoices("TXF78_WORKBENCH_URL"),
        description="歷史 60K JSON 來源（{tf}-{year}.json），暖機用",
    )
    store_max_bars: int = Field(
        default=3000,
        validation_alias=AliasChoices("TXF78_STORE_MAX_BARS"),
        description="VM 持久磁碟保存的 60K 根數上限（需 ≥ 60/60、前 40 根與 23 個日 K 所需）",
    )
    bootstrap_min_bars: int = Field(
        default=1000,
        validation_alias=AliasChoices("TXF78_BOOTSTRAP_MIN_BARS"),
        description="保存的 60K 少於此根數時，從 workbench 抓前一年與今年資料暖機",
    )
    gap_fill_max_days: int = Field(
        default=20,
        validation_alias=AliasChoices("TXF78_GAP_FILL_MAX_DAYS"),
        description="以期交所每筆成交 zip 補齊缺漏交易日的最多天數",
    )
    http_timeout: float = Field(
        default=30.0,
        validation_alias=AliasChoices("TXF78_HTTP_TIMEOUT"),
        description="workbench／期交所下載逾時秒數",
    )

    model_config = {
        "extra": "ignore",
        "populate_by_name": True,
        "env_file": str(PROJECT_ROOT / ".env"),
        "env_file_encoding": "utf-8",
    }


class Settings(BaseSettings):
    """Main application settings"""
    # Sub-settings
    database: DatabaseSettings = DatabaseSettings()
    redis: RedisSettings = RedisSettings()
    fubon: FubonAPISettings = FubonAPISettings()
    telegram: TelegramSettings = TelegramSettings()
    app: AppSettings = AppSettings()
    logging: LoggingSettings = LoggingSettings()
    scanner: ScannerSettings = ScannerSettings()
    indicators: IndicatorSettings = IndicatorSettings()
    alerts: AlertSettings = AlertSettings()
    data_retention: DataRetentionSettings = DataRetentionSettings()
    security: SecuritySettings = SecuritySettings()
    futures: FuturesSettings = FuturesSettings()
    performance: PerformanceSettings = PerformanceSettings()
    data: DataSettings = DataSettings()
    download: DownloadSettings = DownloadSettings()
    strategy: StrategySettings = StrategySettings()
    backtest: BacktestSettings = BacktestSettings()
    ai_analyzer: AIAnalyzerSettings = AIAnalyzerSettings()
    google_sheets: GoogleSheetsSettings = GoogleSheetsSettings()
    mtx_trader: MTXTraderSettings = MTXTraderSettings()
    finmind: FinMindSettings = FinMindSettings()
    ma_cross: MACrossSettings = MACrossSettings()
    mtx_ma_alert: MTXMAAlertSettings = MTXMAAlertSettings()
    txf_strategy78: TXFStrategy78Settings = TXFStrategy78Settings()

    class Config:
        env_file = str(PROJECT_ROOT / ".env")
        env_file_encoding = 'utf-8'
        case_sensitive = False
        extra = 'ignore'

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

        # Create required directories
        self._create_directories()

    def _create_directories(self):
        """Create required directories if they don't exist"""
        # Create logs directory
        log_dir = Path(self.logging.file_path).parent
        log_dir.mkdir(parents=True, exist_ok=True)

        # Create data directories
        for subdir in ["data", "data/backtest", "data/cache", "data/stocks", "data/signals_log"]:
            (PROJECT_ROOT / subdir).mkdir(parents=True, exist_ok=True)

        # Create config directory
        config_dir = PROJECT_ROOT / "config"
        config_dir.mkdir(parents=True, exist_ok=True)

    @property
    def is_development(self) -> bool:
        """Check if running in development mode"""
        return self.app.environment.lower() == "development"

    @property
    def is_production(self) -> bool:
        """Check if running in production mode"""
        return self.app.environment.lower() == "production"

# Global settings instance
settings = Settings()