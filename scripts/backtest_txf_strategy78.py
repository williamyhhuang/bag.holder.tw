#!/usr/bin/env python
"""台指期「回踩吞噬」策略（原策略 7、8 v7 混合版）回測（與即時通知共用 run_strategy）。

資料：txf-chart-workbench 60K／日 K JSON，快取於 data/cache/txf_workbench/。

用法:
  python scripts/backtest_txf_strategy78.py                              # 2024-01-01 起
  python scripts/backtest_txf_strategy78.py --from 2017-01-01 --to 2024-01-01
  python scripts/backtest_txf_strategy78.py --csv reports/txf78_trades.csv
  python scripts/backtest_txf_strategy78.py --refresh                    # 重新下載資料
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config.settings import settings
from src.application.services.txf_strategy78 import EXIT_REASON_LABEL, Bars, run_strategy, summarize
from src.application.services.txf_strategy78_data import fetch_workbench_year

CACHE = Path(__file__).resolve().parent.parent / "data" / "cache" / "txf_workbench"


def load_tf(tf: str, first_year: int, last_year: int, refresh: bool) -> list:
    CACHE.mkdir(parents=True, exist_ok=True)
    rows = []
    for year in range(first_year, last_year + 1):
        path = CACHE / f"{tf}-{year}.json"
        # 今年的檔案持續更新，一律重新下載
        if refresh or year == date.today().year or not path.exists():
            data = fetch_workbench_year(settings.txf_strategy78.workbench_url, tf, year)
            if data:
                path.write_text(json.dumps(data), encoding="utf-8")
        if path.exists():
            rows += json.loads(path.read_text(encoding="utf-8"))
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="回踩吞噬策略 回測")
    parser.add_argument("--from", dest="date_from", default="2024-01-01", help="下引棒時間起（含）")
    parser.add_argument("--to", dest="date_to", default=None, help="下引棒時間迄（不含）")
    parser.add_argument("--csv", type=Path, default=None, help="輸出交易明細 CSV")
    parser.add_argument("--refresh", action="store_true", help="重新下載所有年份")
    args = parser.parse_args()

    start_year = int(args.date_from[:4]) - 1
    last_year = date.today().year
    bars60 = Bars.from_rows(load_tf("60", max(2015, start_year), last_year, args.refresh))
    daily = Bars.from_rows(load_tf("D", max(2014, start_year - 1), last_year, args.refresh))
    trades = run_strategy(bars60, daily, date_from=args.date_from, date_to=args.date_to)

    s = summarize(trades)
    print(f"期間（依下引棒時間）：{args.date_from} ～ {args.date_to or bars60.time[-1]}")
    for key, label in (("all", "全部"), ("long", "做多"), ("short", "做空")):
        print(f"  {label}：{s[key]['count']} 筆，{s[key]['pnl']:+,.0f} 點")
    wins = [t for t in trades if t.pnl > 0]
    if trades:
        print(f"  勝率：{len(wins) / len(trades):.1%}")
    if trades and trades[-1].is_open:
        t = trades[-1]
        print(f"  未平倉：{t.side} {t.entry_time} @ {t.entry_price:.0f}，浮動 {t.pnl:+.0f} 點")

    if args.csv:
        args.csv.parent.mkdir(parents=True, exist_ok=True)
        with args.csv.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["方向", "下引棒", "進場棒", "進場價", "停損價", "出場棒", "出場價", "出場原因", "損益"])
            for t in trades:
                w.writerow([
                    "做多" if t.side == "long" else "做空", t.k_time, t.entry_time,
                    f"{t.entry_price:.0f}", f"{t.stop:.0f}", t.exit_time or "", f"{t.exit_price:.0f}",
                    EXIT_REASON_LABEL[t.side][t.exit_reason], f"{t.pnl:.0f}",
                ])
        print(f"交易明細：{args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
