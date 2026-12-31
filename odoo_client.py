"""Klien XML-RPC Odoo 17."""
import os
import xmlrpc.client
from pathlib import Path

ENV_FILE = Path(__file__).with_name(".env")


def _load_env():
    if not ENV_FILE.exists():
        return {}
    pairs = (line.split("=", 1) for line in ENV_FILE.read_text(encoding="utf-8").splitlines()
             if "=" in line and not line.lstrip().startswith("#"))
    return {k.strip(): v.strip().strip("\"'") for k, v in pairs}


def _transport(url, timeout):
    base = xmlrpc.client.SafeTransport if url.startswith("https://") else xmlrpc.client.Transport

    class TimeoutTransport(base):
        def make_connection(self, host):
            conn = super().make_connection(host)
            conn.timeout = timeout
            return conn

    return TimeoutTransport()


class OdooClient:
    def __init__(self):
        cfg = {**os.environ, **_load_env()}
        keys = ("ODOO_URL", "ODOO_DB", "ODOO_USERNAME", "ODOO_API_KEY")
        missing = [k for k in keys if not cfg.get(k)]
        if missing:
            raise RuntimeError("Konfigurasi belum lengkap: " + ", ".join(missing))
        url, self.db, user, self.key = (cfg[k] for k in keys)
        url = url.rstrip("/")
        timeout = int(cfg.get("ODOO_TIMEOUT") or 30)

        def proxy(path):
            return xmlrpc.client.ServerProxy(
                f"{url}/xmlrpc/2/{path}", transport=_transport(url, timeout), allow_none=True)

        self.uid = proxy("common").authenticate(self.db, user, self.key, {})
        if not self.uid:
            raise RuntimeError("Autentikasi Odoo gagal")
        self.models = proxy("object")

    def execute(self, model, method, args, kwargs=None):
        return self.models.execute_kw(
            self.db, self.uid, self.key, model, method, args, kwargs or {})

    def find_team(self, group_id):
        teams = self.execute(
            "helpdesk.team", "search_read",
            [[("wa_active", "=", True), ("wa_group_id", "ilike", group_id)]],
            {"fields": ["id", "name", "wa_group_id"]})
        matched = [t for t in teams if group_id in
                   [g.strip() for g in (t["wa_group_id"] or "").replace("\n", ",").split(",")]]
        if len(matched) > 1:
            raise RuntimeError(f"Group {group_id} terdaftar di lebih dari satu team")
        return matched[0] if matched else None
