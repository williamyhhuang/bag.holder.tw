#!/usr/bin/env python
"""台指期「回踩吞噬」策略（原策略 7、8 v8）：60K 收盤後判斷進出場，觸發時發 Telegram。

不看實際持倉，依策略自身的虛擬部位（一次一筆、多空共用）發進場／出場通知。
每次執行都以完整 60K 歷史重跑 run_strategy（與回測同一份程式），
只通知「已處理 marker 之後」才發生的事件。

用法:
  python scripts/run_txf_strategy78_alert.py --session day
  python scripts/run_txf_strategy78_alert.py --session night --dry-run   # 只印訊息不發送
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config.settings import settings
from src.application.services.txf_strategy78 import (
    STRATEGY_VERSION,
    Bars,
    format_event,
    format_status,
    new_events,
    run_strategy,
)
from src.application.services.txf_strategy78_data import (
    aggregate_5k,
    candidate_gap_days,
    daily_from_60k,
    fetch_taifex_day,
    fetch_workbench_year,
    has_day_session,
    last_complete_day,
    load_store,
    merge_rows,
    save_store,
)

logger = logging.getLogger(__name__)
_TW = ZoneInfo("Asia/Taipei")
_SYMBOL_RE = re.compile(r"^[A-Z]{3}[A-L]\d$")


def contract_as_of(now: datetime):
    """夜盤屬於下一個交易日：15:00 後以隔天判斷近月（結算日夜盤改用次月）。"""
    return (now + timedelta(days=1)).date() if now.hour >= 15 else now.date()


def pick_symbol(tickers, product: str, as_of) -> Optional[str]:
    from src.application.services.mtx_60m_ma_alert import select_near_month_symbol

    plain = [t for t in tickers if _SYMBOL_RE.match(str(t.get("symbol") or "").upper())]
    return select_near_month_symbol(plain, product=product, as_of=as_of)


async def fetch_session_5k(session: str, now: datetime, product: str) -> tuple[str, list]:
    from src.infrastructure.market_data.fubon_client import FubonClient, get_near_month_symbol

    fubon = settings.fubon
    client = FubonClient(
        user_id=fubon.user_id,
        password=fubon.password,
        cert_path=fubon.cert_path,
        cert_password=fubon.cert_password or fubon.user_id,
        api_key=fubon.api_key,
        is_simulation=fubon.is_simulation,
    )
    as_of = contract_as_of(now)
    async with client:
        tickers = await client.get_futures_tickers(
            product=None,
            session="AFTERHOURS" if session == "night" else "REGULAR",
            contract_type="I",
        )
        symbol = pick_symbol(tickers, product, as_of) or get_near_month_symbol(product, as_of=as_of)
        candles = await client.get_futures_candles(
            symbol, "5", "afterhours" if session == "night" else None
        )
    return symbol, candles


def refresh_history(rows: list, now: datetime) -> list:
    """workbench 暖機 + 期交所補齊缺漏交易日。"""
    cfg = settings.txf_strategy78
    years = [now.year] if len(rows) >= cfg.bootstrap_min_bars else [now.year - 1, now.year]
    wb = []
    for year in years:
        try:
            wb += fetch_workbench_year(cfg.workbench_url, "60", year, cfg.http_timeout)
        except Exception as exc:  # 外部來源失敗不影響當盤通知
            logger.warning("workbench %s 60K 下載失敗：%s", year, exc)
    # workbench 只補本地沒有的 K 棒（本地資料來自期交所／富邦，較新）
    known = {r[0] for r in rows}
    rows = merge_rows([r for r in wb if r[0] not in known], rows)

    include_today = now.hour * 60 + now.minute >= 14 * 60 + 30
    for day in candidate_gap_days(last_complete_day(rows), now.date(), include_today, cfg.gap_fill_max_days):
        try:
            day_rows = fetch_taifex_day(day, cfg.http_timeout)
        except Exception as exc:
            logger.warning("期交所 %s 下載失敗：%s", day, exc)
            continue
        if not has_day_session(day_rows, day):
            logger.info("期交所 %s 無資料或尚缺日盤，略過", day)
            continue
        rows = merge_rows(rows, day_rows)
        logger.info("期交所補齊 %s：%d 根 60K", day, len(day_rows))
    return rows


def run(session: str, store_path: Path, dry_run: bool = False) -> int:
    cfg = settings.txf_strategy78
    if not cfg.enabled:
        logger.info("TXF78_ALERT_ENABLED=false，略過")
        return 0
    now = datetime.now(_TW).replace(tzinfo=None)
    rows = refresh_history(load_store(store_path), now)

    symbol = cfg.product
    try:
        symbol, candles = asyncio.run(fetch_session_5k(session, now, cfg.product))
        live = aggregate_5k(candles, now)
        logger.info("富邦 %s 5K %d 根 → 已收完 60K %d 根", symbol, len(candles), len(live))
        rows = merge_rows(rows, live)
    except Exception as exc:
        logger.error("富邦 5K 取得失敗，僅使用歷史資料：%s", exc)
    save_store(store_path, rows, cfg.store_max_bars)

    if len(rows) < 200:
        logger.warning("60K 資料不足（%d 根），不判斷訊號", len(rows))
        return 0
    bars60 = Bars.from_rows(rows)
    daily = Bars.from_rows(daily_from_60k(rows))
    trades = run_strategy(bars60, daily)
    last_bar = bars60.time[-1]

    marker_path = store_path.with_suffix(store_path.suffix + ".marker")
    marker = marker_path.read_text(encoding="utf-8").strip() if marker_path.exists() else ""
    from src.infrastructure.notification.telegram_notifier import TelegramNotifier

    def send(text: str) -> bool:
        if dry_run:
            print(text + "\n")
            return True
        return TelegramNotifier().send_message(text, parse_mode=None)

    version_path = store_path.with_suffix(store_path.suffix + ".version")
    version = version_path.read_text(encoding="utf-8").strip() if version_path.exists() else ""
    if not marker or version != STRATEGY_VERSION:
        # 首次執行或規則改版：不補發歷史事件，只發目前策略部位
        title = "通知啟用" if not marker else "規則更新"
        open_trade = trades[-1] if trades and trades[-1].is_open else None
        if not send(format_status(open_trade, last_bar, title)):
            return 1
        if not dry_run:
            marker_path.write_text(last_bar, encoding="utf-8")
            version_path.write_text(STRATEGY_VERSION, encoding="utf-8")
        logger.info("%s，marker 設為 %s", title, last_bar)
        return 0

    events = new_events(trades, marker)
    for event in events:
        if not send(format_event(event, symbol)):
            logger.error("Telegram 發送失敗，下次重試：%s %s", event.kind, event.bar_time)
            return 1
        logger.info("回踩吞噬 %s %s 通知成功：%s", event.trade.side, event.kind, event.bar_time)
    if not events:
        current = trades[-1] if trades and trades[-1].is_open else None
        logger.info(
            "無新訊號（最新 60K %s，策略部位：%s）",
            last_bar,
            f"{current.side} @ {current.entry_price:.0f}" if current else "空手",
        )
    if not dry_run:
        marker_path.write_text(last_bar, encoding="utf-8")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="回踩吞噬策略 進出場 Telegram 通知")
    parser.add_argument("--session", choices=["day", "night"], required=True)
    parser.add_argument(
        "--store",
        type=Path,
        default=Path("/tmp/txf78-60m-bars.json"),
        help="60K 保存檔（VM 放持久磁碟；marker 存在同目錄 <store>.marker）",
    )
    parser.add_argument("--dry-run", action="store_true", help="只印出訊息，不發 Telegram、不更新 marker")
    args = parser.parse_args()
    return run(args.session, args.store, args.dry_run)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s — %(message)s",
    )
    code = main()
    # 富邦原生 SDK 在直譯器結束時可能 segfault，直接結束以回傳正確 exit code
    logging.shutdown()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)
