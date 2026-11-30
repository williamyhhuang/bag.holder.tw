"""微台 5K K 棒策略訊號（依富邦實際持倉決定發哪一類通知）。

空手 → 進場訊號；持有多單 → 加碼／出場訊號；持有空單 → 出場訊號。
持倉查詢失敗時只判斷進場訊號。

記號：「5/5」= 5K 的 MA5、「5/20」= 5K 的 MA20、「60/5」= 60K 的 MA5。
「站上」= 前一根收盤 <= 前一根均線，且本根收盤 > 本根均線；「跌破」為鏡像。

做多進場（空手時，任一成立即通知，各自標示觸發原因）：
  L1 三線多排（5K 或 60K 任一符合 MA5>=MA10>=MA20 且斜率皆正）＋ 站上 5/5
  L2 區間低破底拉回收下引線：最低價跌破前 N 根最低點，且下引線 >= 振幅 X%，
     之後 M 根內（含當根）收盤站上 5/5
  L3 60K 長紅棒（實體 > 門檻點數）收完後，5K 低點未跌破其低點，且 5K 收盤站上其高點
     （超過 N 根 60K 未觸發即失效）
做多加碼：持有多單時站上 5/20（同根已出場則不發）
做多出場：跌破 5/5，或 5/5 與 60/5 同時下彎（斜率 < 0）

做空進場（空手時）：
  S1 三線空排（5K 或 60K 任一）＋ 跌破 5/5
  S2 最近一根已完成 60K 為長紅時，5K 收盤跌破其低點（上一根 5K 收盤仍在低點之上）
做空出場：站上 5/5，或紅 K 實體吞噬前根黑 K
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
import json
from pathlib import Path
from typing import Mapping, Optional, Sequence

import numpy as np

from src.application.services.mtx_60m_ma_alert import Bar, _parse_time, evaluate_ma_alert


@dataclass(frozen=True)
class StrategyParams:
    long_red_min_body_pts: float = 500.0
    range_low_lookback: int = 20
    lower_shadow_min_ratio: float = 0.5
    shadow_confirm_bars: int = 5
    long_red_hold_bars: int = 5  # 60K 根數


@dataclass
class StrategyState:
    """跨排程保存的待確認型態（不含部位；部位一律以富邦實際持倉為準）。"""

    last_bar: Optional[str] = None
    # L2：最近一根破底下引線 K 的時間
    shadow_bar: Optional[str] = None
    # L3：最近一根仍有效（低點未破）的 60K 長紅 K
    long_red_bar: Optional[str] = None
    long_red_high: Optional[float] = None
    long_red_low: Optional[float] = None
    # 已登記過的最新 60K 長紅時間（失效後不重複登記同一根）
    long_red_seen: Optional[str] = None


@dataclass(frozen=True)
class StrategyEvent:
    bar_time: datetime
    kind: str  # "entry" / "add" / "exit"
    side: str  # "long" / "short"
    price: float
    reasons: tuple[str, ...]
    ma5: float
    ma20: Optional[float]


def _ma(closes: np.ndarray, period: int, end: int) -> Optional[float]:
    """以 closes[:end] 的最後 period 根計算均線；資料不足回傳 None。"""
    if end < period:
        return None
    return float(closes[end - period:end].mean())


def _cross(closes: np.ndarray, period: int, i: int) -> Optional[str]:
    ma_now = _ma(closes, period, i + 1)
    ma_prev = _ma(closes, period, i)
    if ma_now is None or ma_prev is None:
        return None
    if closes[i - 1] <= ma_prev and closes[i] > ma_now:
        return "up"
    if closes[i - 1] >= ma_prev and closes[i] < ma_now:
        return "down"
    return None


def _slope(closes: np.ndarray, period: int, i: int) -> Optional[float]:
    ma_now = _ma(closes, period, i + 1)
    ma_prev = _ma(closes, period, i)
    if ma_now is None or ma_prev is None:
        return None
    return ma_now - ma_prev


def is_long_red(bar: Bar, min_body: float) -> bool:
    return bar.close - bar.open > min_body


def is_bullish_engulfing(prev: Bar, bar: Bar) -> bool:
    """紅 K 實體吞噬前根黑 K：本根開盤 <= 前根收盤，且本根收盤 >= 前根開盤。"""
    return (
        prev.close < prev.open
        and bar.close > bar.open
        and bar.open <= prev.close
        and bar.close >= prev.open
    )


def is_range_low_shadow(bars: Sequence[Bar], i: int, params: StrategyParams) -> bool:
    """破前 N 根最低點後收回，且下引線 >= 振幅一定比例。"""
    n = params.range_low_lookback
    if i < n:
        return False
    bar = bars[i]
    range_low = min(b.low for b in bars[i - n:i])
    span = bar.high - bar.low
    if bar.low >= range_low or span <= 0:
        return False
    lower_shadow = min(bar.open, bar.close) - bar.low
    return bar.close > range_low and lower_shadow / span >= params.lower_shadow_min_ratio


def _sixty_context(
    bars60: Sequence[Bar], bar5_end: datetime
) -> tuple[Optional[str], Optional[float], list[Bar]]:
    """回傳 5K 收完當下可得的 60K（排列訊號, MA5 斜率, 已完成 60K）。"""
    available = [b for b in bars60 if b.time + timedelta(minutes=60) <= bar5_end]
    # 日盤最後一根 60K（13:00）於 13:30 收完
    available += [
        b for b in bars60
        if b not in available and b.time.hour == 13 and b.time.minute == 0
        and bar5_end >= b.time.replace(minute=30)
    ]
    available.sort(key=lambda b: b.time)
    if not available:
        return None, None, []
    result = evaluate_ma_alert([(b.time, b.close) for b in available])
    closes = np.asarray([b.close for b in available], dtype=float)
    slope = _slope(closes, 5, len(closes) - 1) if len(closes) >= 6 else None
    return (result.signal if result else None), slope, available


def _step(
    bars: Sequence[Bar],
    i: int,
    closes: np.ndarray,
    bars60: Sequence[Bar],
    state: StrategyState,
    params: StrategyParams,
    interval_minutes: int,
    held_sides: Optional[set[str]],
) -> list[StrategyEvent]:
    bar = bars[i]
    prev = bars[i - 1]
    ma5 = _ma(closes, 5, i + 1)
    ma20 = _ma(closes, 20, i + 1)
    cross5 = _cross(closes, 5, i)
    cross20 = _cross(closes, 20, i)
    slope5 = _slope(closes, 5, i)
    align5 = evaluate_ma_alert([(b.time, b.close) for b in bars[max(0, i - 20):i + 1]])
    align5_signal = align5.signal if align5 else None
    align60_signal, slope60, done60 = _sixty_context(bars60, bar.time + timedelta(minutes=interval_minutes))
    events: list[StrategyEvent] = []

    def emit(kind: str, side: str, reasons: list[str]) -> None:
        events.append(StrategyEvent(
            bar_time=bar.time, kind=kind, side=side, price=bar.close,
            reasons=tuple(reasons), ma5=ma5 or 0.0, ma20=ma20,
        ))

    # ── 更新待確認型態 ──────────────────────────────────────────────
    if is_range_low_shadow(bars, i, params):
        state.shadow_bar = bar.time.isoformat()
    last60 = done60[-1] if done60 else None
    seen = _parse_time(state.long_red_seen) if state.long_red_seen else None
    if (
        last60 is not None
        and is_long_red(last60, params.long_red_min_body_pts)
        and (seen is None or last60.time > seen)
    ):
        # 新收完的 60K 長紅：成為 L3 觀察對象
        state.long_red_bar = state.long_red_seen = last60.time.isoformat()
        state.long_red_high, state.long_red_low = last60.high, last60.low
    red_time = _parse_time(state.long_red_bar) if state.long_red_bar else None
    if red_time is not None:
        age = sum(1 for b in done60 if b.time > red_time)
        if bar.low < (state.long_red_low or 0) or age > params.long_red_hold_bars:
            state.long_red_bar = state.long_red_high = state.long_red_low = None

    # ── 持有多單：出場／加碼 ───────────────────────────────────────
    if held_sides is not None and "long" in held_sides:
        reasons = []
        if cross5 == "down":
            reasons.append("跌破 5/5")
        if slope5 is not None and slope60 is not None and slope5 < 0 and slope60 < 0:
            reasons.append("5/5 與 60/5 下彎")
        if reasons:
            emit("exit", "long", reasons)
        elif cross20 == "up":
            emit("add", "long", ["站上 5/20"])

    # ── 持有空單：出場 ───────────────────────────────────────────
    if held_sides is not None and "short" in held_sides:
        reasons = []
        if cross5 == "up":
            reasons.append("站上 5/5")
        if is_bullish_engulfing(prev, bar):
            reasons.append("紅 K 實體吞噬前根黑 K")
        if reasons:
            emit("exit", "short", reasons)

    # ── 空手（或持倉未知）：進場 ──────────────────────────────────
    if not held_sides:
        long_reasons = []
        bull_frames = [n for n, s in (("5K", align5_signal), ("60K", align60_signal)) if s == "long"]
        if cross5 == "up" and bull_frames:
            long_reasons.append(f"三線多排（{'/'.join(bull_frames)}）＋站上 5/5")
        if cross5 == "up" and state.shadow_bar is not None:
            shadow_time = _parse_time(state.shadow_bar)
            age = sum(1 for b in bars[:i + 1] if shadow_time is not None and b.time > shadow_time)
            if age <= params.shadow_confirm_bars:
                long_reasons.append("區間低破底收下引線＋站上 5/5")
        if state.long_red_bar is not None and bar.close > (state.long_red_high or float("inf")):
            long_reasons.append(
                f"60K 長紅低點 {state.long_red_low:.0f} 守住＋站上高點 {state.long_red_high:.0f}"
            )

        short_reasons = []
        bear_frames = [n for n, s in (("5K", align5_signal), ("60K", align60_signal)) if s == "short"]
        if cross5 == "down" and bear_frames:
            short_reasons.append(f"三線空排（{'/'.join(bear_frames)}）＋跌破 5/5")
        if (
            last60 is not None
            and is_long_red(last60, params.long_red_min_body_pts)
            and prev.close >= last60.low > bar.close
        ):
            short_reasons.append(f"跌破前根 60K 長紅低點 {last60.low:.0f}")

        # 多空同時成立時互相矛盾，不通知
        if long_reasons and not short_reasons:
            emit("entry", "long", long_reasons)
            # 型態已用掉，避免下一根重複發同一個進場訊號
            state.shadow_bar = None
            state.long_red_bar = state.long_red_high = state.long_red_low = None
        elif short_reasons and not long_reasons:
            emit("entry", "short", short_reasons)

    return events


def run_strategy(
    bars5: Sequence[Bar],
    bars60: Sequence[Bar],
    state: StrategyState,
    held_sides: Optional[set[str]] = frozenset(),
    params: StrategyParams = StrategyParams(),
    *,
    interval_minutes: int = 5,
) -> tuple[list[StrategyEvent], StrategyState]:
    """依序處理 state.last_bar 之後的已完成 K 棒，回傳事件與新狀態。

    held_sides：目前富邦實際持有的微台方向（{"long"}、{"short"}、空集合 = 空手）；
    None 表示持倉查詢失敗，只判斷進場訊號。
    首次執行（無 last_bar）只處理最新一根，避免歷史 K 棒灌爆通知；
    之前的 K 棒仍會用來計算均線。
    """
    new_state = replace(state)
    bars = list(bars5)
    if len(bars) < 2:
        return [], new_state
    closes = np.asarray([b.close for b in bars], dtype=float)
    last = _parse_time(new_state.last_bar) if new_state.last_bar else None
    if last is None:
        start = len(bars) - 1
    else:
        start = next((i for i, b in enumerate(bars) if b.time > last), len(bars))
    start = max(start, 1)

    events: list[StrategyEvent] = []
    for i in range(start, len(bars)):
        events.extend(_step(bars, i, closes, bars60, new_state, params, interval_minutes, held_sides))
        new_state.last_bar = bars[i].time.isoformat()
    return events, new_state


def load_strategy_state(path: Path) -> StrategyState:
    """讀取型態狀態；舊版虛擬部位欄位會被忽略。"""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return StrategyState()
    if not isinstance(payload, dict):
        return StrategyState()
    known = {k: v for k, v in payload.items() if k in StrategyState.__dataclass_fields__}
    try:
        return StrategyState(**known)
    except TypeError:
        return StrategyState()


def save_strategy_state(path: Path, state: StrategyState) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(asdict(state), ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def position_side(pos: Mapping[str, object]) -> Optional[str]:
    """富邦部位買賣別 → "long" / "short"；無法辨識回傳 None。"""
    text = str(pos.get("buy_sell") or "").lower()
    if "buy" in text or text == "b":
        return "long"
    if "sell" in text or text == "s":
        return "short"
    return None


def _lots(pos: Mapping[str, object]) -> int:
    return int(pos.get("tradable_lot") or 0) or int(pos.get("orig_lots") or 0)


def format_strategy_event(
    symbol: str,
    session: str,
    event: StrategyEvent,
    positions: Optional[Sequence[Mapping[str, object]]] = (),
    interval_minutes: int = 5,
) -> str:
    """策略通知；出場／加碼附上對應方向的實際持倉與未實現損益點數。"""
    session_label = "日盤" if session == "day" else "夜盤"
    side_label = "多單" if event.side == "long" else "空單"
    if event.kind == "entry":
        title = f"{'🟢 做多' if event.side == 'long' else '🔴 做空'}進場訊號"
    elif event.kind == "add":
        title = "➕ 多單加碼訊號"
    else:
        title = f"⚪️ {side_label}出場訊號"
    lines = [
        f"{title}（微台 {interval_minutes}K）",
        f"商品：{symbol}｜{session_label}",
        f"K棒：{event.bar_time.strftime('%Y-%m-%d %H:%M')}｜收盤：{event.price:.0f}",
        f"MA5：{event.ma5:.2f}" + (f"｜MA20：{event.ma20:.2f}" if event.ma20 is not None else ""),
        f"條件：{'；'.join(event.reasons)}",
    ]
    if positions is None:
        lines.append("持倉：查詢失敗（僅判斷進場訊號）")
    elif event.kind == "entry":
        lines.append("持倉：無")
    else:
        sign = 1 if event.side == "long" else -1
        for pos in positions:
            if position_side(pos) != event.side:
                continue
            cost = float(pos.get("price") or 0)
            pnl = (event.price - cost) * sign
            lines.append(
                f"持倉：{pos.get('symbol')} {pos.get('expiry_date')} {side_label} "
                f"{_lots(pos)} 口 @ {cost:.0f}｜損益 {pnl:+.0f} 點"
            )
    return "\n".join(lines)
