
import json
from pathlib import Path

CHEATSHEET_PATH = Path(__file__).resolve().parent / "data" / "server_cheatsheet.json"


def load_server_cheatsheet():
    try:
        raw = json.loads(CHEATSHEET_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"sections": [], "error": f"Не прочитан файл шпаргалки: {exc}"}
    sections = raw.get("sections")
    if not isinstance(sections, list):
        return {"sections": [], "error": "В шпаргалке нет списка sections."}
    clean = []
    for section in sections:
        if not isinstance(section, dict):
            continue
        items = []
        for item in section.get("items") or []:
            if not isinstance(item, dict):
                continue
            kind = item.get("kind") or "note"
            if kind not in ("shell", "note"):
                kind = "note"
            items.append(
                {
                    "title": str(item.get("title") or ""),
                    "kind": kind,
                    "body": str(item.get("body") or ""),
                    "note": str(item.get("note") or ""),
                }
            )
        clean.append(
            {
                "id": str(section.get("id") or ""),
                "title": str(section.get("title") or ""),
                "items": items,
            }
        )
    return {"sections": clean, "error": ""}


def sheet_server_rows():
    from bot.models import Server

    rows = []
    servers = Server.objects.select_related("country").order_by(
        "country__name_for_app",
        "ip_address",
        "pk",
    )
    for server in servers:
        country = ""
        if server.country_id:
            country = server.country.name_for_app or server.country.name or ""
        ip = server.ip_address or ""
        hosting = server.hosting or ""
        label = " · ".join(part for part in (country, hosting, ip) if part) or f"#{server.pk}"
        rows.append(
            {
                "id": server.pk,
                "label": label,
                "ip": ip,
                "user": server.user or "root",
                "password": server.password or "",
                "hosting": hosting,
            }
        )
    return rows
