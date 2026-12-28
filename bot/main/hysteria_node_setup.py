
"""
Общий сертификат, порт 443, journald и эталонная нода для установки Hysteria2.

Ключ сертификата и пароль obfs в логи не попадают.
"""
from __future__ import annotations

import base64
import re
from typing import Any, Optional, Tuple

import paramiko
from django.conf import settings

from bot.main.CelerityAPI import CelerityAPI
from bot.models import Server

_SERVER_PASSWORD_PLACEHOLDERS = frozenset(("", "<PASSWORD>"))

EXPECTED_HYSTERIA_PIN = "939277F789BD5591EEE7DE7A45CF3B4E801560050D3F0B8C0330C52445F01FCC"
EXPECTED_ACL_RULE_COUNT = 25
HYSTERIA_ALPN = "h3"

_PIN_LINE = re.compile(r"HYSTERIA_PIN_SHA256=([0-9A-Fa-f]{64})")
_CERT_PATH_LINE = re.compile(r"HYSTERIA_REF_CERT_PATH=(\S+)")
_KEY_PATH_LINE = re.compile(r"HYSTERIA_REF_KEY_PATH=(\S+)")
_CERT_B64_LINE = re.compile(r"HYSTERIA_REF_CERT_B64=(\S+)")
_KEY_B64_LINE = re.compile(r"HYSTERIA_REF_KEY_B64=(\S+)")

_HYSTERIA_PROCESS = re.compile(r"hysteria", re.IGNORECASE)
_FOREIGN_PROCESS = re.compile(
    r"marzban|xray|sing-box|singbox|nginx|caddy|haproxy|v2ray",
    re.IGNORECASE,
)

READ_REFERENCE_TLS_SCRIPT = r"""#!/bin/bash
set -euo pipefail
CFG=/etc/hysteria/config.yaml
if [ ! -f "$CFG" ]; then
  echo "HYSTERIA_REF_CONFIG_MISSING"
  exit 1
fi
cert="$(awk '/^[[:space:]]*cert:/{print $2; exit}' "$CFG" | tr -d '"' | tr -d "'")"
key="$(awk '/^[[:space:]]*key:/{print $2; exit}' "$CFG" | tr -d '"' | tr -d "'")"
cert="${cert:-/etc/hysteria/cert.pem}"
key="${key:-/etc/hysteria/key.pem}"
echo "HYSTERIA_REF_CERT_PATH=${cert}"
echo "HYSTERIA_REF_KEY_PATH=${key}"
echo "HYSTERIA_REF_CERT_B64=$(base64 -w0 "$cert")"
echo "HYSTERIA_REF_KEY_B64=$(base64 -w0 "$key")"
pin="$(openssl x509 -in "$cert" -outform DER | sha256sum | awk '{print $1}')"
echo "HYSTERIA_PIN_SHA256=${pin}"
"""

PORT_443_CHECK_SCRIPT = r"""#!/bin/bash
set +e
echo "PORT443_BEGIN"
if command -v ss >/dev/null 2>&1; then
  ss -lntup 2>/dev/null | awk 'BEGIN{IGNORECASE=1} $0 ~ /:443[[:space:]]/ {print}'
else
  netstat -lntup 2>/dev/null | awk 'BEGIN{IGNORECASE=1} $0 ~ /:443[[:space:]]/ {print}'
fi
echo "PORT443_END"
"""

JOURNALD_SCRIPT = r"""
mkdir -p /etc/systemd/journald.conf.d
cat > /etc/systemd/journald.conf.d/99-size-limit.conf <<'EOF'
[Journal]
SystemMaxUse=200M
EOF
systemctl restart systemd-journald
echo JOURNALD_SIZE_LIMIT_OK
""".strip()


def nodes_from_list_payload(payload: Any) -> list:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("nodes", "data", "items", "results"):
            inner = payload.get(key)
            if isinstance(inner, list):
                return [item for item in inner if isinstance(item, dict)]
    return []


def node_document(payload: Any) -> dict:
    if isinstance(payload, dict) and isinstance(payload.get("node"), dict):
        return payload["node"]
    return payload if isinstance(payload, dict) else {}


def node_pin(doc: dict) -> str:
    raw = str(doc.get("tlsCertSha256") or doc.get("pinSHA256") or "")
    return raw.replace(":", "").strip().upper()


def node_is_online(doc: dict) -> bool:
    return str(doc.get("status") or "").strip().lower() == "online"


def acl_rules_of(doc: dict) -> list:
    rules = doc.get("aclRules")
    if isinstance(rules, list):
        return [str(item).strip() for item in rules if str(item).strip()]
    return []


def acl_settings_of(doc: dict) -> dict:
    acl = doc.get("acl")
    return acl if isinstance(acl, dict) else {}


def country_iso_for_server(server) -> str:
    country = getattr(server, "country", None)
    if country is None:
        return ""
    name = str(getattr(country, "name", None) or "").strip().upper()
    if len(name) == 2 and name.isalpha():
        return name
    label = str(getattr(country, "name_for_app", None) or getattr(country, "name", None) or "")
    label = label.strip().lower()
    mapping = {
        "великобритания": "GB",
        "англия": "GB",
        "германия": "DE",
        "нидерланды": "NL",
        "казахстан": "KZ",
        "united kingdom": "GB",
        "germany": "DE",
        "netherlands": "NL",
        "kazakhstan": "KZ",
    }
    for needle, iso in mapping.items():
        if needle in label:
            return iso
    return ""


def find_reference_hysteria_node(api: CelerityAPI, exclude_ip: str) -> Tuple[bool, dict, str]:
    """Онлайн-нода Hysteria с общим pin. Саму новую ноду не берём."""
    ok, payload = api.list_nodes()
    if not ok:
        return False, {}, f"Не удалось получить список нод панели: {payload!r}"[:500]
    exclude = (exclude_ip or "").strip()
    matched = []
    online = []
    for item in nodes_from_list_payload(payload):
        ntype = item.get("type") or "hysteria"
        if ntype != "hysteria":
            continue
        ip = str(item.get("ip") or "").strip()
        if not ip or ip == exclude:
            continue
        if not node_is_online(item):
            continue
        online.append(item)
        if node_pin(item) == EXPECTED_HYSTERIA_PIN:
            matched.append(item)
    chosen = matched[0] if matched else None
    if chosen is None:
        for item in online:
            nid = CelerityAPI._extract_group_id(item)
            if not nid:
                continue
            ok_one, doc = api.get_node(nid)
            full = node_document(doc) if ok_one else {}
            if node_pin(full) == EXPECTED_HYSTERIA_PIN or node_pin(item) == EXPECTED_HYSTERIA_PIN:
                chosen = full or item
                break
    if not chosen:
        return False, {}, (
            "Нет онлайн-ноды Hysteria с общим сертификатом. "
            "Эталон нужен, чтобы скопировать cert и key на новую ноду."
        )
    nid = CelerityAPI._extract_group_id(chosen)
    if nid and (not acl_rules_of(chosen) or not node_pin(chosen)):
        ok_one, doc = api.get_node(nid)
        if ok_one:
            chosen = node_document(doc) or chosen
    if len(acl_rules_of(chosen)) != EXPECTED_ACL_RULE_COUNT:
        return False, {}, (
            f"На эталонной ноде ACL содержит {len(acl_rules_of(chosen))} правил, "
            f"нужно {EXPECTED_ACL_RULE_COUNT}."
        )
    return True, chosen, ""


def flatten_setup_logs(data: Any) -> str:
    if isinstance(data, dict):
        logs = data.get("logs")
        if isinstance(logs, list):
            return "\n".join(str(item) for item in logs)
        if isinstance(logs, str):
            return logs
    return "" if data is None else str(data)


def redact_tls_material(text: str) -> str:
    lines = []
    for line in (text or "").splitlines():
        if "HYSTERIA_REF_KEY_B64=" in line or "HYSTERIA_REF_CERT_B64=" in line:
            lines.append(line.split("=", 1)[0] + "=<скрыто>")
        else:
            lines.append(line)
    return "\n".join(lines)


def run_panel_node_script(
    api: CelerityAPI,
    node_id: str,
    script: str,
    *,
    timeout: int = 180,
) -> Tuple[bool, str]:
    """Выполняет скрипт по SSH панели. Hysteria не ставит и порты не прыгает."""
    ok_put, err_put = api.update_node(node_id, {"initScript": script})
    if not ok_put:
        return False, f"Не удалось передать скрипт на сервер: {err_put!r}"[:500]
    ok_setup, data = api.setup_node(
        node_id,
        data={
            "installHysteria": False,
            "setupPortHopping": False,
            "restartService": False,
        },
        request_timeout=timeout,
    )
    api.update_node(node_id, {"initScript": ""})
    logs = flatten_setup_logs(data)
    if not ok_setup and not logs:
        return False, f"Панель не выполнила скрипт: {data!r}"[:500]
    return True, logs


def parse_reference_tls(logs: str) -> Tuple[bool, dict, str]:
    text = logs or ""
    cert_path = _CERT_PATH_LINE.search(text)
    key_path = _KEY_PATH_LINE.search(text)
    cert_b64 = _CERT_B64_LINE.search(text)
    key_b64 = _KEY_B64_LINE.search(text)
    pin = _PIN_LINE.search(text)
    if not (cert_path and key_path and cert_b64 and key_b64 and pin):
        return False, {}, "Эталонная нода не отдала пути и файлы сертификата."
    pin_value = pin.group(1).upper()
    if pin_value != EXPECTED_HYSTERIA_PIN:
        return False, {}, "Сертификат эталонной ноды не совпадает с общим pin."
    try:
        cert_pem = base64.b64decode(cert_b64.group(1)).decode("utf-8")
        key_pem = base64.b64decode(key_b64.group(1)).decode("utf-8")
    except Exception:
        return False, {}, "Файлы сертификата эталонной ноды не прочитались."
    if "BEGIN CERTIFICATE" not in cert_pem or "BEGIN" not in key_pem:
        return False, {}, "На эталонной ноде нет PEM сертификата или ключа."
    return True, {
        "cert_path": cert_path.group(1),
        "key_path": key_path.group(1),
        "cert_pem": cert_pem,
        "key_pem": key_pem,
        "pin": pin_value,
    }, ""


def build_install_shared_tls_script(material: dict) -> str:
    cert_path = material["cert_path"]
    key_path = material["key_path"]
    cert_b64 = base64.b64encode(material["cert_pem"].encode("utf-8")).decode("ascii")
    key_b64 = base64.b64encode(material["key_pem"].encode("utf-8")).decode("ascii")
    return f"""#!/bin/bash
set -euo pipefail
mkdir -p "$(dirname "{cert_path}")" "$(dirname "{key_path}")" /etc/hysteria
echo '{cert_b64}' | base64 -d > "{cert_path}"
echo '{key_b64}' | base64 -d > "{key_path}"
chmod 644 "{cert_path}"
chmod 600 "{key_path}"
{JOURNALD_SCRIPT}
pin="$(openssl x509 -in "{cert_path}" -outform DER | sha256sum | awk '{{print $1}}')"
echo "HYSTERIA_PIN_SHA256=${{pin}}"
"""


def pin_from_logs(logs: str) -> str:
    match = _PIN_LINE.search(logs or "")
    return match.group(1).upper() if match else ""


def port_443_conflict(logs: str) -> str:
    """
    Пустая строка — порт свободен или его уже держит hysteria.
    Иначе имя чужого процесса.
    """
    text = logs or ""
    start = text.find("PORT443_BEGIN")
    end = text.find("PORT443_END")
    block = text[start:end] if start != -1 and end != -1 else text
    listeners = []
    for line in block.splitlines():
        if ":443" not in line:
            continue
        if line.strip() in ("PORT443_BEGIN", "PORT443_END"):
            continue
        listeners.append(line)
    if not listeners:
        return ""
    foreign = []
    for line in listeners:
        if _HYSTERIA_PROCESS.search(line) and not _FOREIGN_PROCESS.search(line):
            continue
        foreign.append(line.strip())
    if not foreign:
        return ""
    sample = foreign[0]
    proc = _FOREIGN_PROCESS.search(sample)
    if proc:
        return proc.group(0)
    return sample[:180]


def verify_node_pin_script(cert_path: str) -> str:
    path = cert_path or "/etc/hysteria/cert.pem"
    return f"""#!/bin/bash
set -euo pipefail
pin="$(openssl x509 -in "{path}" -outform DER | sha256sum | awk '{{print $1}}')"
echo "HYSTERIA_PIN_SHA256=${{pin}}"
systemctl is-active hysteria-server || true
"""


def _ssh_reference(server: Server) -> paramiko.SSHClient:
    ip = (server.ip_address or "").strip()
    user = (server.user or "root").strip() or "root"
    password = (server.password or "").strip()
    key_pem = (getattr(settings, "CELERITY_SSH_PRIVATE_KEY", None) or "").strip()
    if password in _SERVER_PASSWORD_PLACEHOLDERS:
        password = ""
    if not password and not key_pem:
        raise RuntimeError("у эталонного сервера нет SSH-пароля")
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    kwargs = {
        "hostname": ip,
        "username": user,
        "timeout": 30,
        "banner_timeout": 30,
        "auth_timeout": 30,
        "allow_agent": False,
        "look_for_keys": False,
    }
    if key_pem and not password:
        import io

        pkey = None
        for key_cls in (paramiko.Ed25519Key, paramiko.RSAKey, paramiko.ECDSAKey):
            try:
                pkey = key_cls.from_private_key(io.StringIO(key_pem))
                break
            except paramiko.SSHException:
                continue
        if pkey is None:
            raise RuntimeError("не удалось прочитать CELERITY_SSH_PRIVATE_KEY")
        kwargs["pkey"] = pkey
    else:
        kwargs["password"] = password
    client.connect(**kwargs)
    return client


def fetch_reference_tls(api: CelerityAPI, reference: dict) -> Tuple[bool, dict, str]:
    """
    Читает cert/key с эталона по SSH.

    Через setup панели это делать нельзя: setup на чужой ноде заново выпускает
    сертификат и может сменить общий pin.
    """
    ip = str(reference.get("ip") or "").strip()
    if not ip:
        return False, {}, "У эталонной ноды нет IP."
    server = Server.objects.filter(ip_address=ip).select_related("country").first()
    if server is None:
        return False, {}, (
            f"Эталонная нода {ip} есть в панели, но в админке нет сервера с этим IP. "
            "Без SSH-пароля общий сертификат не скопировать."
        )
    client = None
    try:
        client = _ssh_reference(server)
        _stdin, stdout, stderr = client.exec_command(READ_REFERENCE_TLS_SCRIPT, timeout=60)
        logs = stdout.read().decode("utf-8", errors="replace")
        err = stderr.read().decode("utf-8", errors="replace")
        code = stdout.channel.recv_exit_status()
    except Exception as exc:
        return False, {}, f"Не удалось прочитать сертификат эталонной ноды по SSH: {exc}"
    finally:
        if client is not None:
            client.close()
    if code != 0:
        return False, {}, "Эталонная нода не отдала сертификат: " + redact_tls_material(err or logs)[:300]
    return parse_reference_tls(logs)



def _reference_server(reference: dict) -> Tuple[Optional[Server], str]:
    ip = str(reference.get("ip") or "").strip()
    if not ip:
        return None, "У эталонной ноды нет IP."
    server = Server.objects.filter(ip_address=ip).select_related("country").first()
    if server is None:
        return None, (
            f"Эталонная нода {ip} есть в панели, но в админке нет сервера с этим IP. "
            "Без SSH-пароля файлы эталона не скопировать."
        )
    return server, ""


def _sftp_read(server: Server, remote_path: str) -> bytes:
    client = _ssh_reference(server)
    try:
        sftp = client.open_sftp()
        try:
            with sftp.open(remote_path, "rb") as handle:
                return handle.read()
        finally:
            sftp.close()
    finally:
        client.close()


def _sftp_write(server: Server, remote_path: str, payload: bytes) -> None:
    client = _ssh_reference(server)
    try:
        sftp = client.open_sftp()
        try:
            directory = remote_path.rsplit("/", 1)[0]
            try:
                sftp.stat(directory)
            except OSError:
                sftp.mkdir(directory)
            with sftp.open(remote_path, "wb") as handle:
                handle.write(payload)
        finally:
            sftp.close()
    finally:
        client.close()


def _remote_geoip_path(server: Server) -> str:
    client = _ssh_reference(server)
    try:
        command = (
            "for p in /etc/hysteria/geoip.dat /root/geoip.dat /geoip.dat; do "
            "if [ -s \"$p\" ]; then echo \"$p\"; exit 0; fi; done; exit 1"
        )
        _stdin, stdout, _stderr = client.exec_command(command, timeout=30)
        path = stdout.read().decode("utf-8", errors="replace").strip().splitlines()
        code = stdout.channel.recv_exit_status()
    finally:
        client.close()
    if code != 0 or not path:
        return ""
    return path[0].strip()


def fetch_reference_geo_files(reference: dict) -> Tuple[bool, dict, str]:
    """Копирует geosite.dat и geoip.dat с эталона. Без geosite.dat Hysteria не принимает ACL."""
    server, error = _reference_server(reference)
    if server is None:
        return False, {}, error
    geosite_path = str(acl_settings_of(reference).get("geosite") or "/etc/hysteria/geosite.dat").strip()
    try:
        geosite = _sftp_read(server, geosite_path)
    except Exception as exc:
        return False, {}, f"Не удалось прочитать {geosite_path} на эталонной ноде: {exc}"
    if len(geosite) < 1000:
        return False, {}, f"На эталонной ноде файл {geosite_path} пустой или слишком короткий."
    geoip = b""
    geoip_path = str(acl_settings_of(reference).get("geoip") or "").strip() or _remote_geoip_path(server)
    if geoip_path:
        try:
            geoip = _sftp_read(server, geoip_path)
        except Exception as exc:
            return False, {}, f"Не удалось прочитать geoip.dat на эталонной ноде: {exc}"
    return True, {
        "geosite_path": "/etc/hysteria/geosite.dat",
        "geosite": geosite,
        "geoip_path": "/etc/hysteria/geoip.dat",
        "geoip": geoip,
    }, ""


def install_geo_files(server: Server, files: dict) -> Tuple[bool, str]:
    try:
        _sftp_write(server, files["geosite_path"], files["geosite"])
        if files.get("geoip"):
            _sftp_write(server, files["geoip_path"], files["geoip"])
    except Exception as exc:
        return False, f"Не удалось записать geosite.dat на новую ноду: {exc}"
    return True, ""


def install_shared_tls(api: CelerityAPI, node_id: str, material: dict) -> Tuple[bool, str]:
    script = build_install_shared_tls_script(material)
    ok, logs = run_panel_node_script(api, node_id, script, timeout=180)
    safe = redact_tls_material(logs)
    if not ok:
        return False, safe or "Не удалось записать общий сертификат на новую ноду."
    pin = pin_from_logs(logs)
    if pin != EXPECTED_HYSTERIA_PIN:
        return False, "После записи сертификата pin новой ноды не совпал с общим."
    if "JOURNALD_SIZE_LIMIT_OK" not in logs:
        return False, "journald не принял лимит 200M."
    return True, pin


def check_port_443(api: CelerityAPI, node_id: str) -> Tuple[bool, str]:
    ok, logs = run_panel_node_script(api, node_id, PORT_443_CHECK_SCRIPT, timeout=120)
    if not ok:
        return False, logs
    conflict = port_443_conflict(logs)
    if conflict:
        return False, (
            f"Порт 443 уже занят процессом {conflict}. "
            "Установка остановлена, чужой сервис не трогали."
        )
    return True, ""


def verify_installed_pin(api: CelerityAPI, node_id: str, cert_path: str) -> Tuple[bool, str]:
    ok, logs = run_panel_node_script(
        api, node_id, verify_node_pin_script(cert_path), timeout=120
    )
    pin = pin_from_logs(logs)
    if pin != EXPECTED_HYSTERIA_PIN:
        return False, pin or "pin не прочитан"
    return True, pin
