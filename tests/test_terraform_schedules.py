"""確保 Terraform 排程總開關 schedules_enabled 預設關閉，且沒有排程寫死 paused = false"""
import re
from pathlib import Path

TF_DIR = Path(__file__).resolve().parent.parent / "terraform" / "deployable"


def _read(name: str) -> str:
    return (TF_DIR / name).read_text(encoding="utf-8")


def test_schedules_enabled_defaults_to_false():
    m = re.search(r'variable "schedules_enabled"\s*\{(.*?)\n\}', _read("variables.tf"), re.S)
    assert m, "缺少 schedules_enabled 變數"
    assert re.search(r"default\s*=\s*false", m.group(1))


def test_no_scheduler_job_hardcoded_unpaused():
    for name in ("main.tf", "gce.tf"):
        assert not re.search(r"paused\s*=\s*false", _read(name)), f"{name} 有排程寫死 paused = false"


def test_vm_and_ma_cross_follow_master_switch():
    gce = _read("gce.tf")
    assert re.search(r"mtx_vm_enabled\s*=\s*var\.schedules_enabled\s*&&", gce)
    assert 'desired_status = local.mtx_vm_enabled ? null : "TERMINATED"' in gce
    main = _read("main.tf")
    block = main[main.index('resource "google_cloud_scheduler_job" "run_ma_cross"'):]
    assert re.search(r"paused\s*=\s*!var\.schedules_enabled", block.split("\n}\n")[0])


def test_every_scheduler_job_uses_count_switch():
    """暫停的 Cloud Scheduler job 仍會收費，關閉時必須完全不建立"""
    for name in ("main.tf", "gce.tf"):
        text = _read(name)
        blocks = re.split(r'(?=resource "google_cloud_scheduler_job")', text)[1:]
        assert blocks, f"{name} 沒有 scheduler job"
        for b in blocks:
            head = b.split("\n}\n")[0]
            assert re.search(r"count\s*=\s*var\.schedules_enabled \? 1 : 0", head), head.splitlines()[0]
