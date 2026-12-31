"""Dijalankan crontab tiap menit untuk mengirim laporan yang jatuh tempo."""
import fcntl
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from odoo_ticket import reports  # noqa: E402

with open(HERE / "report.lock", "w") as lock:
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit(0)
    reports.run_due()
