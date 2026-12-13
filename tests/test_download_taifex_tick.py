"""scripts/download_taifex_tick.py 舊 tick 檔清理"""
import importlib.util
from datetime import date
from pathlib import Path


def _load():
    path = Path(__file__).resolve().parent.parent / "scripts" / "download_taifex_tick.py"
    spec = importlib.util.spec_from_file_location("download_taifex_tick", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _touch(d: Path, *names):
    for n in names:
        (d / n).write_bytes(b"x")


def test_prunes_daily_zips_older_than_retention(tmp_path):
    mod = _load()
    _touch(tmp_path, "Daily_2026_04_17.zip", "Daily_2026_04_18.zip", "Daily_2026_10_15.zip")

    removed = mod.prune_old_ticks(tmp_path, 180, today=date(2026, 10, 15))

    # cutoff = 2026-04-18：早於 cutoff 才刪
    assert removed == ["Daily_2026_04_17.zip"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Daily_2026_04_18.zip", "Daily_2026_10_15.zip"]


def test_keeps_unrelated_and_malformed_files(tmp_path):
    mod = _load()
    _touch(tmp_path, "2025_fut.zip", "Daily_2020_13_40.zip", "Daily_old.zip", "Daily_2020_01_01.zip")

    removed = mod.prune_old_ticks(tmp_path, 180, today=date(2026, 10, 15))

    assert removed == ["Daily_2020_01_01.zip"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["2025_fut.zip", "Daily_2020_13_40.zip", "Daily_old.zip"]


def test_zero_retention_disables_pruning(tmp_path):
    mod = _load()
    _touch(tmp_path, "Daily_2020_01_01.zip")

    assert mod.prune_old_ticks(tmp_path, 0, today=date(2026, 10, 15)) == []
    assert (tmp_path / "Daily_2020_01_01.zip").exists()


def test_default_retention_is_180_days():
    from config.settings import settings

    assert settings.download.taifex_tick_retention_days == 180


# ── 缺日盤的檔案需重新下載 ─────────────────────────────────────

import zipfile  # noqa: E402

HEADER = "成交日期,商品代號,到期月份(週別),成交時間,成交價格,成交數量(B+S),近月價格,遠月價格,開盤集合競價 \n"


def _zip(path: Path, rows):
    body = HEADER + "".join(f"{d},TMF    ,202612     ,{t},41000,2,-,-, \n" for d, t in rows)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(path.stem + ".csv", body.encode("big5"))


def test_night_only_file_is_incomplete(tmp_path):
    mod = _load()
    path = tmp_path / "Daily_2026_12_02.zip"
    _zip(path, [("20261201", "150000"), ("20261202", "045959")])
    assert mod.has_day_session(path) is False


def test_file_with_same_day_day_session_is_complete(tmp_path):
    mod = _load()
    path = tmp_path / "Daily_2026_12_02.zip"
    _zip(path, [("20261201", "150000"), ("20261202", "84500")])  # 期交所時間可能省略前導 0
    assert mod.has_day_session(path) is True


def test_day_session_of_other_date_does_not_count(tmp_path):
    mod = _load()
    path = tmp_path / "Daily_2026_12_02.zip"
    _zip(path, [("20261201", "100000")])
    assert mod.has_day_session(path) is False


def test_corrupt_or_unrelated_file_is_incomplete(tmp_path):
    mod = _load()
    (tmp_path / "Daily_2026_12_02.zip").write_bytes(b"not a zip")
    assert mod.has_day_session(tmp_path / "Daily_2026_12_02.zip") is False
    assert mod.has_day_session(tmp_path / "other.zip") is False


def test_files_to_download_includes_missing_and_night_only(tmp_path):
    mod = _load()
    _zip(tmp_path / "Daily_2026_12_01.zip", [("20261201", "090000")])  # 完整
    _zip(tmp_path / "Daily_2026_12_02.zip", [("20261201", "150000")])  # 只有夜盤
    available = ["Daily_2026_12_01.zip", "Daily_2026_12_02.zip", "Daily_2026_12_03.zip"]
    assert mod.files_to_download(available, tmp_path) == ["Daily_2026_12_02.zip", "Daily_2026_12_03.zip"]


class _Resp:
    def __init__(self, content):
        self.content = content


class _Session:
    def __init__(self, content):
        self._content = content

    def get(self, url, timeout=None):
        return _Resp(self._content)


def test_download_one_overwrites_existing_file(tmp_path):
    mod = _load()
    old = tmp_path / "Daily_2026_12_02.zip"
    _zip(old, [("20261201", "150000")])
    fresh = tmp_path / "fresh.zip"
    _zip(fresh, [("20261201", "150000"), ("20261202", "100000")])

    assert mod.download_one(old.name, tmp_path, _Session(fresh.read_bytes())) is True
    assert mod.has_day_session(old) is True
    assert not (tmp_path / "Daily_2026_12_02.zip.tmp").exists()


def test_download_one_keeps_old_file_on_bad_response(tmp_path):
    mod = _load()
    old = tmp_path / "Daily_2026_12_02.zip"
    _zip(old, [("20261201", "150000")])
    before = old.read_bytes()

    assert mod.download_one(old.name, tmp_path, _Session(b"<!DOCTYPE html>")) is False
    assert mod.download_one(old.name, tmp_path, _Session(b"garbage")) is False
    assert old.read_bytes() == before
