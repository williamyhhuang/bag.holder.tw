import io
import sys
import zipfile
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from src.application.services import txf_strategy78_data as data
from src.application.services.txf_strategy78 import Trade

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import run_txf_strategy78_alert as alert  # noqa: E402


def test_bucket_start_day_night_and_closed():
    f = data.bucket_start
    assert f(datetime(2026, 1, 5, 8, 45)) == datetime(2026, 1, 5, 8, 45)
    assert f(datetime(2026, 1, 5, 9, 44, 59)) == datetime(2026, 1, 5, 8, 45)
    assert f(datetime(2026, 1, 5, 13, 44)) == datetime(2026, 1, 5, 12, 45)
    assert f(datetime(2026, 1, 5, 13, 45)) is None
    assert f(datetime(2026, 1, 5, 15, 0)) == datetime(2026, 1, 5, 15, 0)
    assert f(datetime(2026, 1, 6, 4, 59)) == datetime(2026, 1, 6, 4, 0)
    assert f(datetime(2026, 1, 6, 5, 0)) is None
    assert f(datetime(2026, 1, 6, 8, 30)) is None


def _zip(lines):
    buf = io.BytesIO()
    header = "成交日期,商品代號,到期月份(週別),成交時間,成交價格,成交數量(B+S),近月價格,遠月價格,開盤集合競價"
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("Daily.csv", "\n".join([header, *lines]).encode("big5"))
    return buf.getvalue()


def test_aggregate_taifex_ticks_near_month_only():
    content = _zip([
        "20260105,TX     ,202601     ,150000,100,2,-,-,*",
        "20260105,TX     ,202601     ,155959,105,2,-,-, ",
        "20260105,TX     ,202602     ,150500,999,2,-,-, ",      # 次月
        "20260105,TX     ,202601/202602,150600,5,2,100,95, ",  # 價差單
        "20260105,MTX    ,202601     ,150700,1,2,-,-, ",        # 其他商品
        "20260105,TX     ,202601     ,160000,103,4,-,-, ",
        "20260106,TX     ,202601     ,124500,110,1,-,-, ",
        "20260106,TX     ,202601     ,134459,108,1,-,-, ",
    ])
    rows = data.aggregate_taifex_ticks(content)
    assert rows == [
        ["2026-01-05 15:00", 100, 105, 100, 105, 4],
        ["2026-01-05 16:00", 103, 103, 103, 103, 4],
        ["2026-01-06 12:45", 110, 110, 108, 108, 2],
    ]
    assert data.has_day_session(rows, date(2026, 1, 6))
    assert not data.has_day_session(rows, date(2026, 1, 5))


def _c(t, o, h, l, c, v=1):
    return {"time": f"{t}:00.000+08:00", "open": o, "high": h, "low": l, "close": c, "volume": v}


def test_aggregate_5k_only_completed_buckets_with_last_slot():
    candles = [_c(f"2026-01-05T{h:02d}:{m:02d}", 100 + i, 110 + i, 90 + i, 105 + i)
               for i, (h, m) in enumerate([(8, 45 + 5 * k) if k < 3 else (9, 5 * (k - 3)) for k in range(12)])]
    candles.append(_c("2026-01-05T09:45", 200, 210, 190, 205))
    rows = data.aggregate_5k(candles, datetime(2026, 1, 5, 9, 46))
    assert rows == [["2026-01-05 08:45", 100, 121, 90, 116, 12]]
    # 尚未到收盤時間
    assert data.aggregate_5k(candles, datetime(2026, 1, 5, 9, 44)) == []
    # 缺最後一根 5K（API 延遲）
    assert data.aggregate_5k(candles[:11], datetime(2026, 1, 5, 9, 50)) == []


def test_merge_rows_later_source_wins_and_sorted():
    a = [["2026-01-05 09:45", 1, 1, 1, 1, 1], ["2026-01-05 08:45", 2, 2, 2, 2, 2]]
    b = [["2026-01-05 09:45", 3, 3, 3, 3, 3]]
    assert data.merge_rows(a, b) == [["2026-01-05 08:45", 2, 2, 2, 2, 2], ["2026-01-05 09:45", 3, 3, 3, 3, 3]]


def test_daily_from_60k_and_last_complete_day():
    rows = [["2026-01-05 12:45", 1, 2, 0.5, 1.5, 9], ["2026-01-05 15:00", 1, 1, 1, 1, 1]]
    assert data.daily_from_60k(rows) == [["2026-01-05 00:00", 1, 2, 0.5, 1.5, 9]]
    assert data.last_complete_day(rows) == date(2026, 1, 5)
    assert data.last_complete_day([]) is None


def test_candidate_gap_days_skips_weekend():
    days = data.candidate_gap_days(date(2026, 12, 11), date(2026, 12, 17), include_today=False, max_days=10)
    assert days == [date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 16)]
    assert data.candidate_gap_days(date(2026, 12, 11), date(2026, 12, 17), True, 2) == [date(2026, 12, 16), date(2026, 12, 17)]
    assert data.candidate_gap_days(None, date(2026, 12, 17), True, 5) == []


def test_store_roundtrip_trims(tmp_path):
    path = tmp_path / "s.json"
    rows = [[f"2026-01-05 0{i}:00", 1, 1, 1, 1, 1] for i in range(5)]
    data.save_store(path, rows, max_bars=3)
    assert [r[0] for r in data.load_store(path)] == [r[0] for r in rows[-3:]]
    path.write_text("bad")
    assert data.load_store(path) == []


# ── 即時通知腳本 ─────────────────────────────────────────────────────────────

def test_contract_as_of_night_uses_next_day():
    assert alert.contract_as_of(datetime(2026, 12, 16, 15, 0)) == date(2026, 12, 17)
    assert alert.contract_as_of(datetime(2026, 12, 17, 2, 0)) == date(2026, 12, 17)
    assert alert.contract_as_of(datetime(2026, 12, 16, 9, 0)) == date(2026, 12, 16)


def test_pick_symbol_ignores_spreads():
    tickers = [
        {"symbol": "TXFL6", "end_date": "2026-12-16"},
        {"symbol": "TXFA7", "end_date": "2027-01-20"},
        {"symbol": "TXFA7-B7", "end_date": "2027-01-20"},
    ]
    assert alert.pick_symbol(tickers, "TXF", date(2026, 12, 17)) == "TXFA7"
    assert alert.pick_symbol(tickers, "TXF", date(2026, 12, 16)) == "TXFL6"


def _open_trade():
    return Trade(side="long", k=1, e=2, entry_time="2026-01-05 10:45", entry_price=100.0, stop=90.0,
                 exit_index=None, exit_time=None, exit_price=105.0, exit_reason="open", pnl=0.0,
                 k_time="2026-01-05 09:45", entry_info={})


@pytest.fixture
def run_env(tmp_path):
    rows = [[f"2026-{m:02d}-{d:02d} {h}", 1, 1, 1, 1, 1]
            for m in (1, 2, 3) for d in range(1, 29) for h in ("08:45", "12:45", "15:00")]
    sent = []

    class FakeNotifier:
        ok = True

        def send_message(self, text, parse_mode=None):
            sent.append(text)
            return FakeNotifier.ok

    async def fake_fetch(session, now, product):
        return "TXFA7", []

    with patch.object(alert, "refresh_history", lambda r, now: rows), \
            patch.object(alert, "fetch_session_5k", fake_fetch), \
            patch("src.infrastructure.notification.telegram_notifier.TelegramNotifier", FakeNotifier):
        yield tmp_path / "store.json", sent, FakeNotifier


def test_run_first_time_sends_status_and_sets_marker(run_env):
    store, sent, _ = run_env
    with patch.object(alert, "run_strategy", lambda b, d: [_open_trade()]):
        assert alert.run("day", store) == 0
    assert "多單 @ 100" in sent[0] and "通知啟用" in sent[0]
    assert store.with_suffix(".json.marker").read_text() == "2026-03-28 15:00"
    assert store.with_suffix(".json.version").read_text() == alert.STRATEGY_VERSION


def test_run_version_change_sends_status_not_history(run_env):
    store, sent, _ = run_env
    store.with_suffix(".json.marker").write_text("2026-01-05 09:45")
    store.with_suffix(".json.version").write_text("v7")
    with patch.object(alert, "run_strategy", lambda b, d: [_open_trade()]):
        assert alert.run("day", store) == 0
    assert len(sent) == 1 and f"規則更新（台指 60K，{alert.STRATEGY_VERSION}）" in sent[0]
    assert store.with_suffix(".json.version").read_text() == alert.STRATEGY_VERSION
    assert store.with_suffix(".json.marker").read_text() == "2026-03-28 15:00"


def test_run_sends_new_events_and_keeps_marker_on_failure(run_env):
    store, sent, notifier = run_env
    marker = store.with_suffix(".json.marker")
    marker.write_text("2026-01-05 09:45")
    store.with_suffix(".json.version").write_text(alert.STRATEGY_VERSION)
    notifier.ok = False
    with patch.object(alert, "run_strategy", lambda b, d: [_open_trade()]):
        assert alert.run("day", store) == 1
    assert marker.read_text() == "2026-01-05 09:45"
    notifier.ok = True
    with patch.object(alert, "run_strategy", lambda b, d: [_open_trade()]):
        assert alert.run("day", store) == 0
    assert "做多進場" in sent[-1]
    assert marker.read_text() == "2026-03-28 15:00"


def test_run_disabled(run_env, monkeypatch):
    store, sent, _ = run_env
    monkeypatch.setattr(alert.settings.txf_strategy78, "enabled", False)
    assert alert.run("day", store) == 0
    assert sent == []


def test_backtest_script_store_merges_and_derives_daily(tmp_path, monkeypatch, capsys):
    import json as _json
    import backtest_txf_strategy78 as bt

    fixture = _json.loads((Path(__file__).parent / "fixtures" / "txf78_60k_2026q4.json").read_text())
    head = [r for r in fixture if r[0] < "2026-10-01"]
    tail = [r for r in fixture if r[0] >= "2026-10-01"]
    store = tmp_path / "store.json"
    data.save_store(store, tail, max_bars=10_000)
    monkeypatch.setattr(bt, "load_tf", lambda tf, a, b, refresh: head if tf == "60" else [])
    monkeypatch.setattr(sys, "argv", ["bt", "--from", "2026-10-01", "--store", str(store)])
    assert bt.main() == 0
    out = capsys.readouterr().out
    assert "～ 2026-11-20" in out and "全部：" in out
