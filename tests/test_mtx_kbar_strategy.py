from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from src.application.services.mtx_60m_ma_alert import (
    Bar,
    completed_bars,
    completed_candles,
    load_candle_state,
    save_candle_state,
)
from src.application.services.mtx_kbar_strategy import (
    StrategyEvent,
    StrategyParams,
    StrategyState,
    format_strategy_event,
    is_bullish_engulfing,
    is_long_red,
    is_range_low_shadow,
    load_strategy_state,
    position_side,
    run_strategy,
    save_strategy_state,
)


TW = ZoneInfo("Asia/Taipei")
START = datetime(2026, 11, 2, 9, 0, tzinfo=TW)
PARAMS = StrategyParams(long_red_min_body_pts=500)


def _bar(i, o, h, low, c, step=5):
    return Bar(START + timedelta(minutes=step * i), o, h, low, c)


def _flat_bars(closes, step=5):
    return [_bar(i, c, c + 1, c - 1, c, step) for i, c in enumerate(closes)]


LONG, SHORT, FLAT = {"long"}, {"short"}, set()


def _run_last(bars, held=FLAT, bars60=(), state=None):
    """只處理最後一根（模擬上一次排程已處理到倒數第二根）。held = 富邦實際持倉方向。"""
    state = state or StrategyState()
    state.last_bar = bars[-2].time.isoformat()
    return run_strategy(bars, list(bars60), state, held, PARAMS)


# ── 型態判斷 ────────────────────────────────────────────────────

def test_long_red_requires_body_above_threshold():
    assert is_long_red(Bar(START, 100, 700, 90, 601), 500)
    assert not is_long_red(Bar(START, 100, 700, 90, 600), 500)
    assert not is_long_red(Bar(START, 700, 710, 100, 100), 500)


def test_bullish_engulfing_uses_body_only():
    prev = Bar(START, 110, 130, 90, 100)  # 黑 K
    assert is_bullish_engulfing(prev, Bar(START, 100, 115, 95, 110))
    # 實體吞噬即可，不需吞影線
    assert is_bullish_engulfing(prev, Bar(START, 99, 120, 98, 111))
    assert not is_bullish_engulfing(prev, Bar(START, 101, 120, 95, 112))
    assert not is_bullish_engulfing(Bar(START, 100, 120, 90, 110), Bar(START, 100, 130, 95, 120))


def test_range_low_shadow_detects_break_and_recover():
    bars = _flat_bars([100] * 20)
    bars.append(_bar(20, 100, 101, 80, 100))  # 破 99 低點後收回，下引線 20/21
    assert is_range_low_shadow(bars, 20, PARAMS)
    bars[-1] = _bar(20, 100, 101, 99.5, 100)  # 沒破底
    assert not is_range_low_shadow(bars, 20, PARAMS)
    bars[-1] = _bar(20, 100, 120, 95, 97)  # 下引線太短 (2/25)
    assert not is_range_low_shadow(bars, 20, PARAMS)


# ── 做多 ────────────────────────────────────────────────────────

def _bull_then_dip():
    closes = list(range(100, 125))  # 多排
    closes += [118]  # 跌破 MA5
    return closes


def test_long_entry_on_bull_alignment_and_ma5_cross_up():
    # 前段多排，最後一根站上 MA5
    closes = [100 + i * 2 for i in range(25)] + [140, 160]
    bars = _flat_bars(closes)
    events, state = _run_last(bars)
    assert [e.kind for e in events] == ["entry"]
    assert events[0].side == "long"
    assert "三線多排（5K）" in events[0].reasons[0]



def test_long_entry_allowed_by_60k_alignment_only():
    closes = [100] * 25 + [99, 101]  # 5K 無排列，最後站上 MA5
    bars = _flat_bars(closes)
    bars60 = [Bar(START - timedelta(hours=30 - i), 0 + 100 + i, 101 + i, 99 + i, 100 + i) for i in range(25)]
    events, _ = _run_last(bars, bars60=bars60)
    assert len(events) == 1
    assert "60K" in events[0].reasons[0]


def _choppy(n, base=100):
    """上下交錯的盤整：均線斜率正負交替，不會形成三線排列。"""
    return [base + (i % 2) for i in range(n)]


def test_no_entry_without_alignment_or_pattern():
    bars = _flat_bars(_choppy(25) + [99, 102])
    events, _ = _run_last(bars)
    assert events == []


def test_range_low_shadow_then_ma5_cross_up_enters_long():
    bars = _flat_bars(_choppy(22))
    bars.append(_bar(22, 99, 101.5, 80, 101))   # 破底收下引線
    bars.append(_bar(23, 100, 100.5, 99, 99.5))
    bars.append(_bar(24, 98, 103, 98, 102))   # 站上 MA5
    state = StrategyState(last_bar=bars[21].time.isoformat())
    events, state = run_strategy(bars, [], state, FLAT, PARAMS)
    assert len(events) == 1
    assert any("區間低破底收下引線" in r for r in events[0].reasons)


def test_range_low_shadow_expires_after_confirm_bars():
    bars = _flat_bars(_choppy(22))
    bars.append(_bar(22, 99, 101.5, 80, 101))
    for i in range(23, 30):
        bars.append(_bar(i, 99.5, 100, 99, 99.5))
    bars.append(_bar(30, 98, 103, 98, 102))
    state = StrategyState(last_bar=bars[21].time.isoformat())
    events, _ = run_strategy(bars, [], state, FLAT, PARAMS)
    assert events == []








def _red60(hours_before=1, o=1000, h=1610, low=990, c=1600):
    """5K 第一根開始前 hours_before 小時起算的 60K 長紅（已收完）。"""
    return Bar(START - timedelta(hours=hours_before), o, h, low, c)


def test_60k_long_red_hold_then_5k_break_high_enters_long():
    bars = _flat_bars(_choppy(22, 1000))
    bars.append(_bar(22, 1001, 1625, 1000, 1620))  # 5K 站上 60K 長紅高點
    events, state = _run_last(bars, bars60=[_red60()])
    assert [(e.kind, e.side) for e in events] == [("entry", "long")]
    assert any("60K 長紅低點 990 守住＋站上高點 1610" in r for r in events[0].reasons)
    assert state.long_red_bar is None


def test_60k_long_red_is_tracked_until_triggered():
    bars = _flat_bars(_choppy(23, 1000))
    _, state = _run_last(bars, bars60=[_red60()])
    assert state.long_red_low == 990 and state.long_red_high == 1610
    assert state.long_red_bar == _red60().time.isoformat()


def test_5k_bar_does_not_count_as_long_red():
    bars = _flat_bars(_choppy(22, 1000))
    bars.append(_bar(22, 1000, 1610, 990, 1600))  # 5K 長紅不再列入型態
    _, state = _run_last(bars, SHORT)
    assert state.long_red_bar is None


def test_60k_long_red_invalidated_when_5k_low_broken():
    bars = _flat_bars(_choppy(22, 1000))
    bars.append(_bar(22, 1000, 1001, 980, 1000))   # 跌破 60K 長紅低點 → 失效
    bars.append(_bar(23, 1000, 1650, 1000, 1620))
    state = StrategyState(last_bar=bars[21].time.isoformat())
    events, state = run_strategy(bars, [_red60()], state, FLAT, PARAMS)
    assert not any(any("60K 長紅低點" in r for r in e.reasons) for e in events)


def test_60k_long_red_expires_after_hold_bars():
    later = [Bar(START - timedelta(hours=h), 1000, 1001, 999, 1000) for h in range(7, 0, -1)]
    bars = _flat_bars(_choppy(22, 1000))
    bars.append(_bar(22, 1001, 1625, 1000, 1620))
    events, state = _run_last(bars, bars60=[_red60(hours_before=8), *later])
    assert not any(any("60K 長紅低點" in r for r in e.reasons) for e in events)
    assert state.long_red_bar is None


def test_add_on_when_holding_long_and_cross_ma20():
    closes = [100] * 25 + [90, 92]
    bars = _flat_bars(closes)
    bars.append(_bar(27, 92, 120, 92, 115))  # 站上 MA5 與 MA20
    events, _ = _run_last(bars, LONG)
    assert [(e.kind, e.reasons) for e in events] == [("add", ("站上 5/20",))]
    # 空手時同一根是進場判斷，不發加碼
    events, _ = _run_last(bars, FLAT)
    assert not any(e.kind == "add" for e in events)


def test_long_exit_only_when_holding_long():
    bars = _flat_bars([100 + i for i in range(25)] + [110])
    events, _ = _run_last(bars, LONG)
    assert [(e.kind, e.side) for e in events] == [("exit", "long")]
    assert "跌破 5/5" in events[0].reasons
    # 持空單時不發多單出場
    events, _ = _run_last(bars, SHORT)
    assert not any(e.side == "long" for e in events)


def test_long_exit_when_5k_and_60k_ma5_turn_down():
    # 5K 收盤在 MA5 上但 MA5 下彎（前 5 根的第一根很高）
    closes = [100] * 20 + [130, 101, 101, 101, 101, 102]
    bars = _flat_bars(closes)
    bars60 = [Bar(START - timedelta(hours=10 - i), 100, 101, 99, c)
              for i, c in enumerate([100, 100, 100, 100, 130, 100, 100, 100, 100, 100])]
    events, _ = _run_last(bars, LONG, bars60)
    assert events and events[0].kind == "exit"
    assert "5/5 與 60/5 下彎" in events[0].reasons


def test_no_entry_signals_while_holding():
    closes = [100 + i * 2 for i in range(25)] + [140, 160]  # 空手時為做多進場
    bars = _flat_bars(closes)
    events, _ = _run_last(bars, LONG)
    assert not any(e.kind == "entry" for e in events)


def test_position_query_failure_only_checks_entries():
    bars = _flat_bars([100 + i for i in range(25)] + [110])  # 跌破 5/5
    events, _ = _run_last(bars, None)
    assert not any(e.kind in ("exit", "add") for e in events)
    closes = [100 + i * 2 for i in range(25)] + [140, 160]
    events, _ = _run_last(_flat_bars(closes), None)
    assert [(e.kind, e.side) for e in events] == [("entry", "long")]


# ── 做空 ────────────────────────────────────────────────────────

def test_short_entry_on_bear_alignment_and_ma5_cross_down():
    closes = [200 - i * 2 for i in range(25)] + [160, 140]
    bars = _flat_bars(closes)
    events, _ = _run_last(bars)
    assert [(e.kind, e.side) for e in events] == [("entry", "short")]
    assert "三線空排（5K）" in events[0].reasons[0]

def test_short_entry_on_5k_break_of_previous_60k_long_red_low():
    bars = _flat_bars(_choppy(22, 1000))
    bars.append(_bar(22, 1000, 1001, 980, 985))
    events, _ = _run_last(bars, bars60=[_red60()])
    assert events[0].side == "short"
    assert "跌破前根 60K 長紅低點 990" in events[0].reasons


def test_short_needs_cross_of_60k_long_red_low():
    # 上一根 5K 已在低點下方 → 不重複觸發
    bars = _flat_bars(_choppy(21, 1000) + [985])
    bars.append(_bar(22, 985, 986, 980, 984))
    events, _ = _run_last(bars, bars60=[_red60()])
    assert not any("60K 長紅" in r for e in events for r in e.reasons)


def test_short_exit_on_bullish_engulfing():
    bars = _flat_bars([100] * 24)
    bars.append(_bar(24, 99, 100, 90, 92))   # 黑 K
    bars.append(_bar(25, 91, 100, 90, 99.5))  # 實體吞噬（仍在 MA5 下）
    events, _ = _run_last(bars, SHORT)
    assert [(e.kind, e.side) for e in events] == [("exit", "short")]
    assert "紅 K 實體吞噬前根黑 K" in events[0].reasons


def test_short_exit_on_ma5_cross_up():
    closes = [100 + i * 2 for i in range(25)] + [140, 160]
    events, _ = _run_last(_flat_bars(closes), SHORT)
    assert [(e.kind, e.side) for e in events] == [("exit", "short")]
    assert "站上 5/5" in events[0].reasons


def test_holding_both_sides_checks_both_exits():
    closes = [100 + i * 2 for i in range(25)] + [140, 160]  # 站上 5/5
    events, _ = _run_last(_flat_bars(closes), {"long", "short"})
    assert ("exit", "short") in [(e.kind, e.side) for e in events]


# ── 執行流程與狀態 ──────────────────────────────────────────────

def test_first_run_only_processes_latest_bar_and_is_idempotent():
    closes = [100 + i * 2 for i in range(25)] + [140, 160]
    bars = _flat_bars(closes)
    events, state = run_strategy(bars, [], StrategyState(), FLAT, PARAMS)
    assert len(events) == 1
    assert state.last_bar == bars[-1].time.isoformat()
    again, _ = run_strategy(bars, [], state, FLAT, PARAMS)
    assert again == []


def test_state_round_trip(tmp_path):
    path = tmp_path / "s.json"
    state = StrategyState(last_bar="x", shadow_bar="y", long_red_low=1.5)
    save_strategy_state(path, state)
    assert load_strategy_state(path) == state
    # 舊版虛擬部位欄位直接忽略
    path.write_text('{"side": "long", "entry_price": 1, "last_bar": "z"}')
    assert load_strategy_state(path) == StrategyState(last_bar="z")
    assert load_strategy_state(tmp_path / "missing.json") == StrategyState()
    path.write_text("[1]")
    assert load_strategy_state(path) == StrategyState()


FITM_SHORT = {"symbol": "FITM", "expiry_date": "202612", "buy_sell": "BSAction.Sell",
              "price": 100.0, "orig_lots": 2, "tradable_lot": 2}
FITM_LONG = {**FITM_SHORT, "buy_sell": "BSAction.Buy", "price": 80.0, "orig_lots": 1, "tradable_lot": 1}


def test_format_exit_lists_matching_positions_with_pnl():
    event = StrategyEvent(START, "exit", "short", 90, ("站上 5/5",), 91, 95)
    text = format_strategy_event("TMFL6", "night", event, [FITM_SHORT, FITM_LONG])
    assert "⚪️ 空單出場訊號（微台 5K）" in text and "夜盤" in text
    assert "持倉：FITM 202612 空單 2 口 @ 100｜損益 +10 點" in text
    assert "@ 80" not in text  # 多單部位不列在空單出場訊息


def test_format_entry_and_query_failure():
    entry = StrategyEvent(START, "entry", "long", 100, ("a", "b"), 99, None)
    text = format_strategy_event("TMFL6", "day", entry, [])
    assert "🟢 做多進場訊號" in text and "a；b" in text and "持倉：無" in text
    assert "持倉：查詢失敗" in format_strategy_event("TMFL6", "day", entry, None)


def test_position_side_parses_fubon_buy_sell():
    assert position_side(FITM_LONG) == "long"
    assert position_side(FITM_SHORT) == "short"
    assert position_side({"buy_sell": ""}) is None


# ── OHLC 狀態相容 ───────────────────────────────────────────────

def test_completed_bars_keeps_ohlc_and_legacy_close_only_state(tmp_path):
    now = START + timedelta(minutes=30)
    candles = [
        {"time": START.isoformat(), "close": 100},  # 舊狀態檔格式
        {"time": (START + timedelta(minutes=5)).isoformat(), "open": 100, "high": 110, "low": 95, "close": 105},
        {"time": (START + timedelta(minutes=28)).isoformat(), "open": 1, "high": 1, "low": 1, "close": 1},  # 未收完
    ]
    bars = completed_bars(candles, now=now, session="day", interval_minutes=5)
    assert bars[0] == Bar(START, 100, 100, 100, 100)
    assert bars[1].high == 110 and bars[1].low == 95
    assert len(bars) == 2
    assert completed_candles(candles, now=now, session="day", interval_minutes=5)[1][1] == 105

    path = tmp_path / "bars.json"
    save_candle_state(path, bars)
    assert load_candle_state(path)[1]["high"] == 110
    assert completed_bars(load_candle_state(path), now=now, session="day", interval_minutes=5) == bars


# ── runner：通知失敗不推進狀態 ─────────────────────────────────────

def test_runner_kbar_notify_retries_when_telegram_fails(tmp_path):
    from unittest.mock import patch
    from tests.test_mtx_60m_ma_alert import _load_runner

    runner = _load_runner()
    bars = _flat_bars([100 + i * 2 for i in range(25)] + [140, 160])
    state_file = tmp_path / "5m.json"
    marker = state_file.with_suffix(".json.kbar-strategy.json")
    sent = []

    class Notifier:
        ok = False

        def send_message(self, message, parse_mode=None):
            sent.append(message)
            return Notifier.ok

    with patch.object(runner, "TelegramNotifier", Notifier):
        runner._notify_kbar_strategy("TMFL6", "day", 5, bars, [], [], state_file)
        assert not marker.exists()  # 失敗：不保存，下次重試
        Notifier.ok = True
        runner._notify_kbar_strategy("TMFL6", "day", 5, bars, [], [], state_file)
        assert load_strategy_state(marker).last_bar == bars[-1].time.isoformat()
        runner._notify_kbar_strategy("TMFL6", "day", 5, bars, [], [], state_file)

    assert len(sent) == 2 and "做多進場訊號" in sent[-1]


def test_runner_treats_unknown_buy_sell_as_query_failure(tmp_path):
    from unittest.mock import patch
    from tests.test_mtx_60m_ma_alert import _load_runner

    runner = _load_runner()
    bars = _flat_bars([100 + i * 2 for i in range(25)] + [140, 160])
    sent = []

    class Notifier:
        def send_message(self, message, parse_mode=None):
            sent.append(message)
            return True

    odd = {**FITM_LONG, "buy_sell": "?"}
    with patch.object(runner, "TelegramNotifier", Notifier):
        runner._notify_kbar_strategy("TMFL6", "day", 5, bars, [], [odd], tmp_path / "5m.json")
    assert len(sent) == 1 and "持倉：查詢失敗" in sent[0]
