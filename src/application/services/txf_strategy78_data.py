"""策略 7、8 即時通知的 60K 資料來源。

60K 的切法與 txf-chart-workbench 相同（K 棒時間為開始時間）：
  日盤 08:45、09:45、10:45、11:45、12:45（12:45 涵蓋到 13:45）
  夜盤 15:00、16:00 … 04:00（04:00 涵蓋到 05:00）
日 K 只用到收盤價，等於當天 12:45 那根 60K 的收盤，因此由 60K 推得。

資料來源（後者覆蓋前者）：
  1. txf-chart-workbench 歷史 60K JSON（暖機用，可能落後數日）
  2. 期交所每筆成交 Daily_YYYY_MM_DD.zip（補齊已收盤的交易日，近月 TX）
  3. 富邦 intraday 5K（當盤即時，聚合成 60K）
"""
from __future__ import annotations

import io
import json
import logging
import re
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable, Mapping, Optional, Sequence

logger = logging.getLogger(__name__)

TIME_FMT = "%Y-%m-%d %H:%M"
DAY_OPEN = 8 * 60 + 45
DAY_CLOSE = 13 * 60 + 45
NIGHT_OPEN = 15 * 60
NIGHT_CLOSE = 5 * 60

Row = list  # [time, open, high, low, close, volume]


def bucket_start(dt: datetime) -> Optional[datetime]:
    """成交時間（或 5K 開始時間）所屬 60K 的開始時間；非交易時段回傳 None。"""
    dt = dt.replace(second=0, microsecond=0, tzinfo=None)
    minutes = dt.hour * 60 + dt.minute
    if DAY_OPEN <= minutes < DAY_CLOSE:
        start = DAY_OPEN + (minutes - DAY_OPEN) // 60 * 60
        return dt.replace(hour=start // 60, minute=start % 60)
    if minutes >= NIGHT_OPEN or minutes < NIGHT_CLOSE:
        return dt.replace(minute=0)
    return None


def bucket_end(start: datetime) -> datetime:
    """60K 收盤時間：日盤 12:45 那根為 13:45，其餘皆 +60 分。"""
    return start + timedelta(minutes=60)


def _merge_price(bars: dict, key: str, o: float, h: float, l: float, c: float, v: float) -> None:
    bar = bars.get(key)
    if bar is None:
        bars[key] = [key, o, h, l, c, v]
    else:
        bar[2] = max(bar[2], h)
        bar[3] = min(bar[3], l)
        bar[4] = c
        bar[5] += v


# ── 期交所每筆成交 ───────────────────────────────────────────────────────────

_MONTH_RE = re.compile(r"^\d{6}$")


def aggregate_taifex_ticks(content: bytes, product: str = "TX") -> list[Row]:
    """期交所 Daily zip → 近月（當檔最近到期月）60K。排除價差單與週契約。"""
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if not names:
            return []
        text = zf.read(names[0]).decode("big5", errors="ignore")
    trades = []
    for line in text.splitlines()[1:]:
        parts = line.split(",")
        if len(parts) < 6 or parts[1].strip() != product:
            continue
        month = parts[2].strip()
        if not _MONTH_RE.match(month):
            continue
        try:
            dt = datetime.strptime(parts[0].strip() + parts[3].strip().zfill(6), "%Y%m%d%H%M%S")
            price, volume = float(parts[4]), float(parts[5])
        except ValueError:
            continue
        trades.append((month, dt, price, volume))
    if not trades:
        return []
    near = min(t[0] for t in trades)
    bars: dict = {}
    for month, dt, price, volume in trades:
        if month != near:
            continue
        start = bucket_start(dt)
        if start is None:
            continue
        _merge_price(bars, start.strftime(TIME_FMT), price, price, price, price, volume)
    return [bars[k] for k in sorted(bars)]


def has_day_session(rows: Sequence[Row], trading_day: date) -> bool:
    return any(r[0] == f"{trading_day.isoformat()} 12:45" for r in rows)


# ── 富邦 5K ──────────────────────────────────────────────────────────────────

def aggregate_5k(candles: Iterable[Mapping[str, object]], now: datetime) -> list[Row]:
    """富邦 5K → 已收完的 60K。

    需同時符合：現在時間 ≥ 該 60K 收盤時間，且最後一根 5K（收盤前 5 分）已出現，
    避免 API 資料延遲時把缺尾巴的 60K 當成已完成。
    """
    now_naive = now.replace(tzinfo=None) if now.tzinfo is None else now.astimezone(_tw()).replace(tzinfo=None)
    bars: dict = {}
    last_slot: dict = {}
    for candle in sorted(candles, key=lambda c: str(c.get("time") or "")):
        dt = _parse_dt(candle.get("time"))
        if dt is None:
            continue
        try:
            o, h, l, c = (float(candle.get(f) or 0) for f in ("open", "high", "low", "close"))
            v = float(candle.get("volume") or 0)
        except (TypeError, ValueError):
            continue
        if min(o, h, l, c) <= 0:
            continue
        start = bucket_start(dt)
        if start is None:
            continue
        key = start.strftime(TIME_FMT)
        _merge_price(bars, key, o, h, l, c, v)
        last_slot[key] = max(last_slot.get(key, dt), dt)
    done = []
    for key in sorted(bars):
        end = bucket_end(datetime.strptime(key, TIME_FMT))
        if now_naive >= end and last_slot[key] >= end - timedelta(minutes=5):
            done.append(bars[key])
    return done


def _tw():
    from zoneinfo import ZoneInfo
    return ZoneInfo("Asia/Taipei")


def _parse_dt(value: object) -> Optional[datetime]:
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str) and value:
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(_tw()).replace(tzinfo=None)
    return dt


# ── 合併、日 K、儲存 ─────────────────────────────────────────────────────────

def merge_rows(*sources: Iterable[Row]) -> list[Row]:
    """依時間合併，同一時間以後面的來源為準。"""
    merged: dict = {}
    for rows in sources:
        for r in rows:
            merged[str(r[0])] = [str(r[0]), *(float(x) for x in r[1:6])]
    return [merged[k] for k in sorted(merged)]


def daily_from_60k(rows: Sequence[Row]) -> list[Row]:
    """由 60K 推得日 K：日期 = 有 12:45 那根的交易日，收盤 = 12:45 那根收盤。

    策略只用日 K 收盤價（日/20 與收盤比較），開高低僅供參考。
    """
    daily = []
    for r in rows:
        if r[0].endswith(" 12:45"):
            day = r[0][:10]
            daily.append([f"{day} 00:00", r[1], r[2], r[3], r[4], r[5]])
    return daily


def last_complete_day(rows: Sequence[Row]) -> Optional[date]:
    for r in reversed(rows):
        if r[0].endswith(" 12:45"):
            return date.fromisoformat(r[0][:10])
    return None


def load_store(path: Path) -> list[Row]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(payload, list):
        return []
    return merge_rows([r for r in payload if isinstance(r, list) and len(r) >= 6])


def save_store(path: Path, rows: Sequence[Row], max_bars: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(list(rows)[-max_bars:]), encoding="utf-8")
    tmp.replace(path)


def candidate_gap_days(last_day: Optional[date], today: date, include_today: bool, max_days: int) -> list[date]:
    """需要用期交所資料補齊的平日（假日下載失敗會略過）。"""
    if last_day is None:
        return []
    end = today if include_today else today - timedelta(days=1)
    days = []
    d = last_day + timedelta(days=1)
    while d <= end:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days[-max_days:]


# ── 網路抓取 ─────────────────────────────────────────────────────────────────

def fetch_workbench_year(base_url: str, tf: str, year: int, timeout: float = 20) -> list[Row]:
    import requests

    url = f"{base_url.rstrip('/')}/{tf}-{year}.json"
    resp = requests.get(url, timeout=timeout)
    if resp.status_code != 200:
        logger.warning("workbench %s 回應 %s", url, resp.status_code)
        return []
    data = resp.json()
    return [r for r in data if isinstance(r, list) and len(r) >= 6]


TAIFEX_DAILY_URL = "https://www.taifex.com.tw/file/taifex/Dailydownload/DailydownloadCSV"
TAIFEX_PAGE_URL = "https://www.taifex.com.tw/cht/3/dlFutPrevious30DaysSalesData"


def fetch_taifex_day(day: date, timeout: float = 30) -> list[Row]:
    """下載期交所 Daily zip 並聚合成 60K；檔案不存在（假日）或非 zip 回傳空陣列。"""
    import requests

    url = f"{TAIFEX_DAILY_URL}/Daily_{day:%Y_%m_%d}.zip"
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
        "Referer": TAIFEX_PAGE_URL,
    }
    resp = requests.get(url, timeout=timeout, headers=headers)
    if resp.status_code != 200 or not zipfile.is_zipfile(io.BytesIO(resp.content)):
        return []
    return aggregate_taifex_ticks(resp.content)
