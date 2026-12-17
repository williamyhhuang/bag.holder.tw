import json
from pathlib import Path

import numpy as np
import pytest

from src.application.services.txf_strategy78 import (
    Bars,
    Params,
    StrategyEvent,
    Trade,
    atr,
    candidate_trades,
    daily_index_map,
    format_event,
    format_status,
    new_events,
    run_strategy,
    select_trades,
    sma,
    summarize,
)
from src.application.services.txf_strategy78_data import daily_from_60k

FIXTURE = Path(__file__).parent / "fixtures" / "txf78_60k_2026q4.json"


@pytest.fixture(scope="module")
def real_data():
    rows = json.loads(FIXTURE.read_text())
    return Bars.from_rows(rows), Bars.from_rows(daily_from_60k(rows))


def _trade(side="long", e=10, exit_index=12, entry_time="2026-01-01 09:45", exit_time="2026-01-01 11:45",
           reason="ma20", pnl=100.0):
    return Trade(
        side=side, k=e - 1, e=e, entry_time=entry_time, entry_price=100.0, stop=90.0,
        exit_index=exit_index, exit_time=exit_time, exit_price=200.0, exit_reason=reason, pnl=pnl,
        k_time="2026-01-01 08:45",
    )


# ── 指標 ─────────────────────────────────────────────────────────────────────

def test_sma_includes_current_bar_and_nan_warmup():
    out = sma(np.array([1.0, 2.0, 3.0, 4.0]), 3)
    assert np.isnan(out[0]) and np.isnan(out[1])
    assert out[2] == pytest.approx(2.0)
    assert out[3] == pytest.approx(3.0)


def test_atr_uses_true_range_then_wilder_smoothing():
    n = 20
    bars = Bars.from_rows([[f"t{i:02d}", 100, 110, 100, 105, 1] for i in range(n)])
    out = atr(bars, 14)
    assert out[0] == 10  # 第一根只有 H-L
    assert out[14] == 10  # i < 15 為 TR
    assert out[15] == pytest.approx((10 * 13 + 10) / 14)
    # 跳空：TR 取 |H - 前收|
    gap = Bars.from_rows([["a", 100, 101, 99, 100, 1], ["b", 120, 121, 119, 120, 1]])
    assert atr(gap)[1] == 21


def test_daily_index_map_uses_daily_from_1245_bar():
    bars60 = Bars.from_rows([[t, 1, 1, 1, 1, 0] for t in (
        "2026-01-05 11:45", "2026-01-05 12:45", "2026-01-05 15:00", "2026-01-06 08:45",
    )])
    daily = Bars.from_rows([["2026-01-02 00:00", 1, 1, 1, 1, 0], ["2026-01-05 00:00", 1, 1, 1, 1, 0]])
    assert list(daily_index_map(bars60, daily)) == [0, 1, 1, 1]


def test_negated_swaps_high_low():
    b = Bars.from_rows([["t", 10, 12, 8, 11, 0]]).negated()
    assert (b.open[0], b.high[0], b.low[0], b.close[0]) == (-10, -8, -12, -11)


# ── 規格抽查交易 ─────────────────────────────────────────────────────────────

def test_spec_long_trade_2026_10_13(real_data):
    bars60, daily = real_data
    t = next(t for t in candidate_trades(bars60, daily) if t.entry_time == "2026-10-13 21:00")
    assert t.side == "long"
    assert t.k_time == "2026-10-13 20:00"
    assert (t.entry_price, t.stop) == (48718, 48420)
    assert (t.exit_time, t.exit_price, t.exit_reason, t.pnl) == ("2026-10-13 22:00", 48663, "ma20", -60)
    info = t.entry_info
    assert round(info["s5"]) == 48561 and round(info["s10"]) == 48546
    assert info["s20"] == pytest.approx(48704.6) and round(info["s60"]) == 49061
    assert info["daily_date"] == "2026-10-13" and info["daily_close"] == 48392
    assert round(info["d20"]) == 48024


def test_spec_short_trade_2026_11_13(real_data):
    bars60, daily = real_data
    t = next(t for t in candidate_trades(bars60, daily) if t.entry_time == "2026-11-13 22:00")
    assert t.side == "short"
    assert (t.entry_price, t.stop) == (43529, 44270)
    assert (t.exit_time, t.exit_price, t.exit_reason, t.pnl) == ("2026-11-18 15:00", 40605, "ma20", 2919)


def test_short_is_mirror_of_long_without_bear_stack_filter(real_data):
    bars60, daily = real_data
    shorts = [t for t in candidate_trades(bars60, daily) if t.side == "short"]
    mirrored = [t for t in candidate_trades(bars60.negated(), daily.negated()) if t.side == "long"]
    # 鏡像資料的做多仍檢查三線空排，所以只會是做空的子集合
    assert {t.e for t in mirrored} <= {t.e for t in shorts}
    assert shorts


def test_run_strategy_one_position_and_date_filter(real_data):
    bars60, daily = real_data
    trades = run_strategy(bars60, daily, date_from="2026-10-01", date_to="2026-11-20")
    assert all("2026-10-01" <= t.k_time < "2026-11-20" for t in trades)
    for prev, nxt in zip(trades, trades[1:]):
        assert nxt.e > prev.exit_index
    assert summarize(trades)["all"]["count"] == len(trades)


# ── 部位挑選 ─────────────────────────────────────────────────────────────────

def test_select_trades_skips_overlap_and_prefers_long_on_tie():
    long_ = _trade("long", e=10, exit_index=15)
    short = _trade("short", e=10, exit_index=12)
    overlap = _trade("short", e=15, exit_index=20)
    later = _trade("long", e=16, exit_index=None, reason="open")
    blocked = _trade("short", e=30, exit_index=31)
    chosen = select_trades([long_, short, overlap, later, blocked], last_index=40)
    assert chosen == [long_, later]


# ── 通知 ─────────────────────────────────────────────────────────────────────

def test_new_events_after_marker_sorted_exit_first():
    a = _trade(entry_time="2026-01-01 09:45", exit_time="2026-01-02 10:45")
    b = _trade(entry_time="2026-01-02 11:45", exit_time=None, exit_index=None, reason="open")
    events = new_events([a, b], "2026-01-01 09:45")
    assert [(ev.kind, ev.bar_time) for ev in events] == [("exit", "2026-01-02 10:45"), ("entry", "2026-01-02 11:45")]
    assert new_events([a, b], "2026-01-02 11:45") == []


def test_format_entry_and_exit_messages(real_data):
    bars60, daily = real_data
    t = next(t for t in candidate_trades(bars60, daily) if t.entry_time == "2026-10-13 21:00")
    entry = format_event(StrategyEvent("entry", t.entry_time, t), "TXFX6")
    assert "做多進場" in entry and "48718" in entry and "停損：48420（風險 298 點）" in entry
    assert "日/20 48024" in entry and "下引棒：2026-10-13 20:00" in entry
    exit_ = format_event(StrategyEvent("exit", t.exit_time, t), "TXFX6")
    assert "根收盤" not in entry
    assert "做多出場" in exit_ and "收破 60/20 且下彎" in exit_ and "-60 點" in exit_


def test_format_status():
    assert "空手" in format_status(None, "2026-01-01 12:45")
    open_trade = _trade(side="short", exit_index=None, exit_time=None, reason="open")
    assert "空單 @ 100" in format_status(open_trade, "2026-01-01 12:45")


def test_params_defaults_match_spec():
    p = Params()
    assert (p.shadow_min_ratio, p.range_lookback, p.flat_atr_ratio, p.room_lookback) == (0.3, 20, 0.2, 40)
    assert (p.daily_slope_lag, p.cost_pts) == (3, 5)
    assert p.no_entry_hours == (0, 1, 2, 3, 4)


def test_no_entry_in_early_morning(real_data):
    bars60, daily = real_data
    loose = candidate_trades(bars60, daily, Params(no_entry_hours=()))
    early = [t for t in loose if int(t.entry_time[11:13]) <= 4]
    assert early  # 不擋凌晨時確實有 00:00–04:00 的吞噬棒
    strict = candidate_trades(bars60, daily)
    assert all(int(t.entry_time[11:13]) > 4 for t in strict)
    assert {t.e for t in strict} == {t.e for t in loose} - {t.e for t in early}


def test_exits_only_stop_or_ma20(real_data):
    bars60, daily = real_data
    assert {t.exit_reason for t in candidate_trades(bars60, daily)} <= {"stop", "ma20", "open"}
