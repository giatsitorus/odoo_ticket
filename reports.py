"""Link portal, daftar tiket outstanding, dan jadwal laporan per grup."""
import os
import re
import shutil
import sqlite3
import subprocess
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .odoo_client import OdooClient, load_env

DB_FILE = Path(__file__).with_name("processed.db")
DAY_NAMES = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
LIMIT = 10


def _cfg():
    return {**os.environ, **load_env()}


def ticket_link(client, ticket_id):
    """Link portal yang bisa dibuka tanpa login. None jika gagal."""
    try:
        row = client.execute("helpdesk.ticket", "read", [[ticket_id], ["access_token"]])[0]
        token = row.get("access_token")
        if not token:
            token = str(uuid.uuid4())
            client.execute("helpdesk.ticket", "write", [[ticket_id], {"access_token": token}])
        cfg = _cfg()
        base = (cfg.get("ODOO_PUBLIC_URL") or cfg.get("ODOO_URL", "")).rstrip("/")
        return f"{base}/my/ticket/{ticket_id}?access_token={token}"
    except Exception:
        return None


def outstanding(client, team, gid):
    """Tiket yang belum di stage folded, khusus yang dibuat dari grup ini."""
    domain = [("team_id", "=", team["id"]), ("stage_id.fold", "=", False),
              ("description", "ilike", gid)]
    total = client.execute("helpdesk.ticket", "search_count", [domain])
    if not total:
        return "Tidak ada tiket outstanding untuk grup ini."
    rows = client.execute("helpdesk.ticket", "search_read", [domain],
                          {"fields": ["name", "stage_id"], "order": "id asc", "limit": LIMIT})
    lines = [f"Tiket outstanding {team['name']}: {total}"]
    for row in rows:
        stage = row["stage_id"][1] if row["stage_id"] else "-"
        lines.append(f"\n#{row['id']} {row['name']}\nStatus: {stage}")
        link = ticket_link(client, row["id"])
        if link:
            lines.append(link)
    if total > LIMIT:
        lines.append(f"\nDan {total - LIMIT} tiket lainnya.")
    return "\n".join(lines)


def _db():
    db = sqlite3.connect(DB_FILE, timeout=30)
    db.execute("CREATE TABLE IF NOT EXISTS schedule "
               "(gid TEXT PRIMARY KEY, days TEXT, times TEXT, sent TEXT)")
    return db


def set_schedule(gid, days, times):
    """days: 1=Senin..7=Minggu, times: ['HH:MM']. Return None jika tidak valid."""
    try:
        days = sorted({int(d) for d in days if 1 <= int(d) <= 7})
        times = sorted({f"{h:02d}:{m:02d}" for h, m in
                        (map(int, re.fullmatch(r"(\d{1,2})[:.](\d{2})", str(t)).groups())
                         for t in times) if h < 24 and m < 60})
    except (TypeError, ValueError, AttributeError):
        return None
    if not days or not times or len(times) > 4:
        return None
    with _db() as db:
        db.execute("INSERT OR REPLACE INTO schedule VALUES (?,?,?,'')",
                   (gid, ",".join(map(str, days)), ",".join(times)))
    return describe_schedule(gid)


def stop_schedule(gid):
    with _db() as db:
        db.execute("DELETE FROM schedule WHERE gid = ?", (gid,))


def describe_schedule(gid):
    with _db() as db:
        row = db.execute("SELECT days, times FROM schedule WHERE gid = ?", (gid,)).fetchone()
    if not row:
        return "Laporan otomatis untuk grup ini tidak aktif."
    days = ", ".join(DAY_NAMES[int(d) - 1] for d in row[0].split(","))
    tz = _cfg().get("BOT_TZ") or "Asia/Jakarta"
    return f"Laporan otomatis aktif.\nHari: {days}\nJam: {row[1].replace(',', ', ')} ({tz})"


def _send(gid, message):
    hermes = _cfg().get("HERMES_BIN") or shutil.which("hermes") or "hermes"
    subprocess.run([hermes, "send", "--to", f"whatsapp:{gid}", "--file", "-"],
                   input=message, text=True, check=True, capture_output=True, timeout=120)


def run_due(now=None, send=_send):
    now = now or datetime.now(ZoneInfo(_cfg().get("BOT_TZ") or "Asia/Jakarta"))
    with _db() as db:
        rows = db.execute("SELECT gid, days, times, sent FROM schedule").fetchall()
    client = None
    for gid, days, times, sent in rows:
        if str(now.isoweekday()) not in days.split(","):
            continue
        for at in times.split(","):
            hour, minute = map(int, at.split(":"))
            slot = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            key = slot.strftime("%Y-%m-%d %H:%M")
            if not (slot <= now < slot + timedelta(minutes=10)) or sent == key:
                continue
            try:
                client = client or OdooClient()
                team = client.find_team(gid)
                if team:  # grup yang sudah dinonaktifkan di Odoo dilewati
                    send(gid, outstanding(client, team, gid))
                with _db() as db:
                    db.execute("UPDATE schedule SET sent = ? WHERE gid = ?", (key, gid))
            except Exception as exc:
                print(f"Gagal kirim laporan {gid}: {exc}")
