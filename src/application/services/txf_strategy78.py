"""台指期「回踩吞噬」策略（原策略 7、8 v7 混合版）（日 K 定方向、60K 定進出場）。

規格：docs/txf_strategy78_spec.md。回測（scripts/backtest_txf_strategy78.py）與
即時 Telegram 通知（scripts/run_txf_strategy78_alert.py）共用本模組的 run_strategy，
確保兩者邏輯一致。

記號：「60/20」= 60K 的 20 均、「日/20」= 日 K 的 20 均。
做空 = 把價格取負號後套用做多規則（H' = −L、L' = −H），但不檢查「60K 不是三線空排」。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Sequence

import numpy as np


@dataclass(frozen=True)
class Params:
    shadow_min_ratio: float = 0.3      # 下引線佔整根比例
    range_lookback: int = 20           # 回檔不破前 N 根最低點
    flat_atr_ratio: float = 0.2        # 60/5 走平：降幅 < 0.2 ATR
    room_lookback: int = 40            # 上方空間：前 N 根最高點
    daily_slope_lag: int = 3           # 日/20 比 N 天前高
    no_follow_bars: int = 3            # 進場後第 N 根仍未延續則出場
    cost_pts: float = 5.0              # 每筆成本（點）
    atr_period: int = 14


@dataclass(frozen=True)
class Bars:
    """K 棒陣列；time 為 "YYYY-MM-DD HH:MM"（K 棒開始時間），字串排序即時間排序。"""

    time: list[str]
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray

    @classmethod
    def from_rows(cls, rows: Sequence[Sequence]) -> "Bars":
        rows = sorted(rows, key=lambda r: r[0])
        return cls(
            time=[str(r[0]) for r in rows],
            open=np.asarray([float(r[1]) for r in rows]),
            high=np.asarray([float(r[2]) for r in rows]),
            low=np.asarray([float(r[3]) for r in rows]),
            close=np.asarray([float(r[4]) for r in rows]),
        )

    def __len__(self) -> int:
        return len(self.time)

    def negated(self) -> "Bars":
        return Bars(self.time, -self.open, -self.low, -self.high, -self.close)


@dataclass(frozen=True)
class Trade:
    side: str               # "long" / "short"
    k: int                  # 下引（上引）棒索引
    e: int                  # 吞噬棒（進場棒）索引
    entry_time: str
    entry_price: float
    stop: float
    exit_index: Optional[int]
    exit_time: Optional[str]
    exit_price: float
    exit_reason: str        # "stop" / "ma20" / "no_follow" / "open"
    pnl: float
    k_time: str = ""
    # 進場時的參考數值（通知用）
    entry_info: dict = field(default_factory=dict, compare=False, repr=False)

    @property
    def is_open(self) -> bool:
        return self.exit_reason == "open"


EXIT_REASON_LABEL = {
    "long": {"stop": "收破停損", "ma20": "收破 60/20 且下彎", "no_follow": "第 3 根未延續", "open": "未平倉"},
    "short": {"stop": "收破停損", "ma20": "站上 60/20 且上彎", "no_follow": "第 3 根未延續", "open": "未平倉"},
}


def sma(values: np.ndarray, period: int) -> np.ndarray:
    """簡單移動平均（含第 i 根）；資料不足為 NaN。"""
    out = np.full(len(values), np.nan)
    if len(values) >= period:
        csum = np.cumsum(np.insert(values.astype(float), 0, 0.0))
        out[period - 1:] = (csum[period:] - csum[:-period]) / period
    return out


def atr(bars: Bars, period: int = 14) -> np.ndarray:
    n = len(bars)
    out = np.zeros(n)
    for i in range(n):
        h, l = bars.high[i], bars.low[i]
        if i == 0:
            tr = h - l
        else:
            c = bars.close[i - 1]
            tr = max(h - l, abs(h - c), abs(l - c))
        out[i] = tr if i < period + 1 else (out[i - 1] * (period - 1) + tr) / period
    return out


def daily_index_map(bars60: Bars, daily: Bars) -> np.ndarray:
    """60K 第 i 根可用的已完成日 K 索引 d(i)；無可用者為 -1。

    日 K 日期 + " 12:45" ≤ 60K 時間 才可用（當天 12:45 那根 60K 起）。
    """
    keys = [t[:10] + " 12:45" for t in daily.time]
    out = np.full(len(bars60), -1, dtype=int)
    j = -1
    for i, t in enumerate(bars60.time):
        while j + 1 < len(keys) and keys[j + 1] <= t:
            j += 1
        out[i] = j
    return out


def _candidates(
    bars: Bars, daily: Bars, dmap: np.ndarray, side: str, params: Params,
    check_bear_stack: bool,
) -> list[Trade]:
    """以做多規則計算候選交易（做空時傳入取負號後的資料）。"""
    O, H, L, C = bars.open, bars.high, bars.low, bars.close
    n = len(bars)
    s5, s10, s20, s60 = (sma(C, p) for p in (5, 10, 20, 60))
    a = atr(bars, params.atr_period)
    d20 = sma(daily.close, 20)
    sign = 1.0 if side == "long" else -1.0
    trades: list[Trade] = []
    lb = params.range_lookback
    start = max(lb, 3)
    for k in range(start, n - 1):
        e = k + 1
        span = H[k] - L[k]
        if span <= 0 or (min(O[k], C[k]) - L[k]) / span < params.shadow_min_ratio:
            continue
        if not (L[k] > L[k - lb:k].min() and L[k] <= s20[k]):
            continue
        d = dmap[e]
        lag = params.daily_slope_lag
        if d < 0 or d - lag < 0 or np.isnan(d20[d - lag]):
            continue
        if not (daily.close[d] > d20[d] and d20[d] > d20[d - lag]):
            continue
        if np.isnan(s5[k - 3]) or not (s5[e] - s5[k] >= -params.flat_atr_ratio * a[e] and s5[k] < s5[k - 3]):
            continue
        if not (C[e] > O[e] and C[e] > H[k]):
            continue
        if check_bear_stack and s5[e] < s10[e] < s20[e]:
            continue
        P, stop = C[e], L[e]
        R = P - stop
        mx = H[max(0, e - params.room_lookback):e].max()
        if mx > P and mx - P < R:
            continue
        if not np.isnan(s60[e]) and s60[e] > P and s60[e] - P < R:
            continue

        exit_index, exit_price, reason = None, C[n - 1], "open"
        for i in range(e + 1, n):
            if C[i] < stop:
                reason = "stop"
            elif C[i] < s20[i] and s20[i] < s20[i - 1]:
                reason = "ma20"
            elif i - e == params.no_follow_bars and C[i] <= P:
                reason = "no_follow"
            else:
                continue
            exit_index, exit_price = i, C[i]
            break
        pnl = exit_price - P - params.cost_pts
        trades.append(Trade(
            side=side, k=k, e=e, entry_time=bars.time[e], entry_price=float(sign * P),
            stop=float(sign * stop),
            exit_index=exit_index,
            exit_time=bars.time[exit_index] if exit_index is not None else None,
            exit_price=float(sign * exit_price), exit_reason=reason, pnl=float(pnl),
            k_time=bars.time[k],
            entry_info={
                "s5": float(sign * s5[e]), "s10": float(sign * s10[e]), "s20": float(sign * s20[e]),
                "s60": float(sign * s60[e]), "atr": float(a[e]),
                "daily_date": daily.time[d][:10], "daily_close": float(sign * daily.close[d]),
                "d20": float(sign * d20[d]),
            },
        ))
    return trades


def candidate_trades(bars60: Bars, daily: Bars, params: Params = Params()) -> list[Trade]:
    """所有做多、做空候選交易（各自獨立計算出場），依進場棒排序，同棒做多在前。"""
    dmap = daily_index_map(bars60, daily)
    longs = _candidates(bars60, daily, dmap, "long", params, check_bear_stack=True)
    shorts = _candidates(bars60.negated(), daily.negated(), dmap, "short", params, check_bear_stack=False)
    return sorted(longs + shorts, key=lambda t: (t.e, 0 if t.side == "long" else 1))


def select_trades(candidates: Sequence[Trade], last_index: int) -> list[Trade]:
    """一次只持有一筆：進場棒必須大於上一筆已選交易的出場棒。"""
    chosen: list[Trade] = []
    busy_until = -1
    for t in candidates:
        if t.e <= busy_until:
            continue
        chosen.append(t)
        busy_until = t.exit_index if t.exit_index is not None else last_index
    return chosen


def run_strategy(
    bars60: Bars, daily: Bars, params: Params = Params(),
    date_from: Optional[str] = None, date_to: Optional[str] = None,
) -> list[Trade]:
    """回測／即時共用：回傳依部位規則挑選後的交易（依下引棒時間篩選區間）。"""
    cands = [
        t for t in candidate_trades(bars60, daily, params)
        if (date_from is None or t.k_time >= date_from) and (date_to is None or t.k_time < date_to)
    ]
    return select_trades(cands, len(bars60) - 1)


def summarize(trades: Sequence[Trade]) -> dict:
    def agg(ts):
        return {"count": len(ts), "pnl": round(sum(t.pnl for t in ts), 1)}
    return {
        "all": agg(trades),
        "long": agg([t for t in trades if t.side == "long"]),
        "short": agg([t for t in trades if t.side == "short"]),
    }


# ── 即時通知 ─────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class StrategyEvent:
    kind: str        # "entry" / "exit"
    bar_time: str    # 觸發的 60K（進場棒或出場棒）
    trade: Trade


def new_events(trades: Sequence[Trade], after: str) -> list[StrategyEvent]:
    """marker（已處理到的 60K 時間）之後才發生的進場／出場事件，依時間排序。"""
    events = []
    for t in trades:
        if t.entry_time > after:
            events.append(StrategyEvent("entry", t.entry_time, t))
        if t.exit_time is not None and t.exit_time > after:
            events.append(StrategyEvent("exit", t.exit_time, t))
    return sorted(events, key=lambda ev: (ev.bar_time, 0 if ev.kind == "exit" else 1))


def format_event(event: StrategyEvent, symbol: str = "TXF", params: Params = Params()) -> str:
    t = event.trade
    side_label = "做多" if t.side == "long" else "做空"
    if event.kind == "entry":
        info = t.entry_info
        risk = abs(t.entry_price - t.stop)
        stop_rule = "收盤跌破" if t.side == "long" else "收盤站上"
        ma_rule = "收破 60/20 且 60/20 下彎" if t.side == "long" else "站上 60/20 且 60/20 上彎"
        follow = "未高於" if t.side == "long" else "未低於"
        daily_cmp = ">" if t.side == "long" else "<"
        return "\n".join([
            f"{'🟢' if t.side == 'long' else '🔴'} 回踩吞噬 {side_label}進場（台指 60K）",
            f"商品：{symbol}｜進場棒：{t.entry_time}",
            f"進場價：{t.entry_price:.0f}｜停損：{t.stop:.0f}（風險 {risk:.0f} 點）",
            f"日K {info.get('daily_date')}：收 {info.get('daily_close', 0):.0f} {daily_cmp} 日/20 {info.get('d20', 0):.1f}",
            f"60/5 {info.get('s5', 0):.1f}｜60/10 {info.get('s10', 0):.1f}｜60/20 {info.get('s20', 0):.1f}｜60/60 {info.get('s60', 0):.1f}",
            f"{'下引棒' if t.side == 'long' else '上引棒'}：{t.k_time}",
            f"出場（60K 收盤判斷）：{stop_rule} {t.stop:.0f} 停損；{ma_rule} 停利；"
            f"第 {params.no_follow_bars} 根收盤{follow}進場價出場",
        ])
    reason = EXIT_REASON_LABEL[t.side].get(t.exit_reason, t.exit_reason)
    return "\n".join([
        f"⚪️ 回踩吞噬 {side_label}出場（台指 60K）",
        f"商品：{symbol}｜出場棒：{t.exit_time}",
        f"原因：{reason}",
        f"出場價：{t.exit_price:.0f}｜進場：{t.entry_time} @ {t.entry_price:.0f}",
        f"損益：{t.pnl:+.0f} 點（已扣成本 {params.cost_pts:.0f} 點）",
    ])


def format_status(trade: Optional[Trade], last_bar: str) -> str:
    """首次執行時的部位摘要。"""
    if trade is None or not trade.is_open:
        return f"ℹ️ 回踩吞噬 通知啟用（台指 60K）\n最新 60K：{last_bar}\n目前策略部位：空手"
    side_label = "多單" if trade.side == "long" else "空單"
    return "\n".join([
        "ℹ️ 回踩吞噬 通知啟用（台指 60K）",
        f"最新 60K：{last_bar}",
        f"目前策略部位：{side_label} @ {trade.entry_price:.0f}（{trade.entry_time} 進場）｜停損 {trade.stop:.0f}",
    ])
