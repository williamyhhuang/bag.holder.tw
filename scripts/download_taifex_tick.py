"""
下載 TAIFEX 期交所每筆成交 tick 資料（Daily_YYYY_MM_DD.zip）

從「前30個交易日期貨每筆成交資料」頁面取得可用清單，自動補下載本地缺少的檔案。

期交所的 Daily_YYYY_MM_DD.zip 會先發布只含前一晚夜盤的版本，日盤收盤後才補上當日日盤。
排程 14:31 執行時常拿到只有夜盤的檔案，因此本地已存在但「缺當日日盤」的檔案，
只要仍在期交所 30 日清單內，就會重新下載覆蓋（下一次排程自動補齊）。

下載後刪除超過保留天數的 Daily_*.zip（settings.download.taifex_tick_retention_days，預設 180 天），
避免 GCS 上的 taifex_tick.tar.gz 無限成長。

用法:
  python scripts/download_taifex_tick.py           # 補下載所有缺少的（最多近 30 個交易日）
  python scripts/download_taifex_tick.py --out data/taifex_tick
  python scripts/download_taifex_tick.py --retention-days 0   # 不清理舊檔
"""
from __future__ import annotations

import io
import re
import sys
import time
import zipfile
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

PAGE_URL = "https://www.taifex.com.tw/cht/3/dlFutPrevious30DaysSalesData"
BASE_URL = "https://www.taifex.com.tw/file/taifex/Dailydownload/DailydownloadCSV"
DEFAULT_OUT = Path(__file__).parent.parent / "data" / "taifex_tick"
SLEEP_SEC = 1.5
_DAILY_RE = re.compile(r"^Daily_(\d{4})_(\d{2})_(\d{2})\.zip$")


def prune_old_ticks(out_dir: Path, retention_days: int, today: Optional[date] = None) -> list[str]:
    """刪除檔名日期早於 today - retention_days 的 Daily_*.zip，回傳刪除的檔名。

    retention_days <= 0 時不清理；檔名不符格式的檔案一律保留。
    """
    if retention_days <= 0:
        return []
    cutoff = (today or date.today()) - timedelta(days=retention_days)
    removed: list[str] = []
    for path in sorted(out_dir.glob("Daily_*.zip")):
        m = _DAILY_RE.match(path.name)
        if not m:
            continue
        try:
            file_date = date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            continue
        if file_date < cutoff:
            path.unlink()
            removed.append(path.name)
    return removed


DAY_SESSION = ("084500", "134500")


def has_day_session(path: Path) -> bool:
    """檔案是否含檔名當日的日盤成交（08:45–13:45）；無法解析時視為不完整。"""
    m = _DAILY_RE.match(path.name)
    if not m:
        return False
    day = f"{m[1]}{m[2]}{m[3]}"
    try:
        with zipfile.ZipFile(path) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if not names:
                return False
            with zf.open(names[0]) as raw:
                for line in io.TextIOWrapper(raw, encoding="big5", errors="ignore"):
                    parts = line.split(",", 4)
                    if len(parts) < 4 or parts[0].strip() != day:
                        continue
                    t = parts[3].strip().zfill(6)
                    if DAY_SESSION[0] <= t <= DAY_SESSION[1]:
                        return True
    except (zipfile.BadZipFile, OSError, KeyError):
        return False
    return False


def files_to_download(available: list[str], out_dir: Path) -> list[str]:
    """期交所清單中，本地缺少或缺當日日盤（需重新下載）的檔案。"""
    result = []
    for fname in available:
        path = out_dir / fname
        if not path.exists() or not has_day_session(path):
            result.append(fname)
    return result


def fetch_available(session: requests.Session) -> list[str]:
    """從 TAIFEX 頁面解析可下載的 zip 清單"""
    resp = session.get(PAGE_URL, timeout=15)
    resp.raise_for_status()
    return sorted(set(re.findall(r"Daily_\d{4}_\d{2}_\d{2}\.zip", resp.text)))


def download_one(fname: str, out_dir: Path, session: requests.Session) -> bool:
    """下載並寫入（存在時覆蓋）；先寫暫存檔再替換，避免下載失敗毀損舊檔。"""
    dest = out_dir / fname
    url = f"{BASE_URL}/{fname}"
    resp = session.get(url, timeout=30)
    content = resp.content

    if b"<HTML" in content[:20] or content[:5].upper() == b"<!DOC":
        print(f"  [err]  {fname} — 回傳 HTML（非 zip）")
        return False

    if not zipfile.is_zipfile(io.BytesIO(content)):
        print(f"  [err]  {fname} — 不是有效的 zip")
        return False

    replaced = dest.exists()
    tmp = dest.with_suffix(".zip.tmp")
    tmp.write_bytes(content)
    tmp.replace(dest)
    note = "重新下載" if replaced else "新下載"
    if not has_day_session(dest):
        note += "，仍缺當日日盤（下次排程再補）"
    print(f"  [ok]   {fname} ({len(content)//1024} KB，{note})")
    return True


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="補下載 TAIFEX 每筆成交 tick zip")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="輸出目錄")
    parser.add_argument(
        "--retention-days",
        type=int,
        default=None,
        help="保留天數，超過者刪除（預設 settings.download.taifex_tick_retention_days；0 = 不清理）",
    )
    args = parser.parse_args()
    retention_days = args.retention_days
    if retention_days is None:
        from config.settings import settings
        retention_days = settings.download.taifex_tick_retention_days

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    with requests.Session() as sess:
        sess.headers["User-Agent"] = (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
        )
        sess.headers["Referer"] = PAGE_URL

        print("從 TAIFEX 取得可用清單...")
        available = fetch_available(sess)
        missing = files_to_download(available, out_dir)
        print(f"可用: {len(available)} 個，缺少或缺日盤: {len(missing)} 個\n")

        ok = skip = err = 0
        for fname in missing:
            if download_one(fname, out_dir, sess):
                ok += 1
                time.sleep(SLEEP_SEC)
            else:
                err += 1

        skip = len(available) - len(missing)

    print(f"\n完成：下載 {ok} 筆，跳過 {skip} 筆，失敗 {err} 筆")
    removed = prune_old_ticks(out_dir, retention_days)
    if removed:
        print(f"已刪除超過 {retention_days} 天的 tick 檔 {len(removed)} 個：{removed[0]} ～ {removed[-1]}")
    existing = sorted(out_dir.glob("Daily_*.zip"))
    if existing:
        print(f"目錄現有資料：{existing[0].name} ～ {existing[-1].name}（共 {len(existing)} 個）")


if __name__ == "__main__":
    main()
