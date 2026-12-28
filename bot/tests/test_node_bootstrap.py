
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings


from bot.main.celerity_node_bootstrap import (

    HYSTERIA_PIN_INIT_SCRIPT,
    bootstrap_celerity_for_server,
    build_celerity_node_payload,
    ensure_hysteria_salamander,
    new_salamander_password,

    generated_config_has_salamander,
    hysteria_restart_looks_failed,
    pin_sha256_from_setup_logs,
    resolve_celerity_node_sni,
    setup_response_pending,
    wait_for_marzban_node,
)
from bot.main.celerity_panel_form import (
    obfs_form_fields,
    reset_panel_session_cache,
    save_node_obfs_via_panel,
)
from bot.main.marzban_node_bootstrap import build_marzban_node_install_script


_PEM = """-----BEGIN CERTIFICATE-----
MIIB
-----END CERTIFICATE-----
"""


class _Country:
    name = "NL"
    name_for_app = "Нидерланды 🇳🇱"


class _Server:
    pk = 7
    ip_address = "203.0.113.10"
    hosting = "FVD NL1"
    user = "root"
    password = "secret"
    country = _Country()
    is_c3celeryty_activated = False


class MarzbanInstallScriptTests(SimpleTestCase):
    def test_script_writes_real_pem_and_official_compose(self):
        script = build_marzban_node_install_script(_PEM)
        self.assertIn("-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----", script)
        self.assertNotIn("\\nMIIB", script)
        self.assertIn('SSL_CLIENT_CERT_FILE: "/var/lib/marzban-node/cert.pem"', script)
        self.assertIn('SERVICE_PORT: "62050"', script)
        self.assertIn('XRAY_API_PORT: "62051"', script)
        self.assertIn('SERVICE_PROTOCOL: "rest"', script)
        self.assertIn("echo \"MARZBAN_NODE_UP\"", script)
        self.assertIn("HYSTERIA_PIN_SHA256=", script)
        self.assertIn("{{.State.Running}}", script)
        self.assertIn("compose_up_ok", script)
        self.assertIn("docker install failed", script)


class CeleritySniTests(SimpleTestCase):
    @override_settings(CELERITY_NODE_SNI="")
    def test_empty_sni_setting_defaults_to_bing(self):
        self.assertEqual(resolve_celerity_node_sni(), "bing.com")

    @override_settings(CELERITY_NODE_SNI="bing.com", CELERITY_SSH_PORT=22, CELERITY_NODE_PORT=443)
    def test_payload_includes_sni(self):
        body = build_celerity_node_payload(_Server(), "group-1", "hysteria")
        self.assertEqual(body["sni"], "bing.com")
        self.assertNotIn("domain", body)
        self.assertEqual(body["portRange"], "443")
        self.assertTrue(body["useTlsFiles"])
        self.assertEqual(body["country"], "NL")

    def test_role_payload_sends_obfs_with_the_node_and_disables_hopping(self):
        password = new_salamander_password()
        body = build_celerity_node_payload(
            _Server(), "group-1", "hysteria", obfs_password=password
        )
        self.assertEqual(len(password), 16)
        self.assertTrue(password.isalnum())
        self.assertEqual(body["obfs"], {"type": "salamander", "password": password})
        self.assertEqual(body["portRange"], "443")
        self.assertEqual(body["subscriptionVariants"], "tls")
        self.assertIn("User=root", HYSTERIA_PIN_INIT_SCRIPT)
        self.assertIn("Group=root", HYSTERIA_PIN_INIT_SCRIPT)


_READY_NODE = {
    "_id": "node-1",
    "status": "online",
    "portRange": "443",
    "obfs": {"type": "salamander", "password": "keep-me"},
    "aclRules": [f"rule-{i}" for i in range(25)],
    "acl": {"geosite": "/etc/hysteria/geosite.dat", "type": "inline"},
    "country": "NL",
    "flag": "🇳🇱",
}


def _patch_hysteria_install(test):
    material = {
        "cert_path": "/etc/hysteria/cert.pem",
        "key_path": "/etc/hysteria/key.pem",
        "cert_pem": "CERT",
        "key_pem": "KEY",
        "pin": "939277F789BD5591EEE7DE7A45CF3B4E801560050D3F0B8C0330C52445F01FCC",
    }
    patches = [
        patch(
            "bot.main.celerity_node_bootstrap.find_reference_hysteria_node",
            return_value=(True, dict(_READY_NODE, ip="203.0.113.9"), ""),
        ),
        patch(
            "bot.main.celerity_node_bootstrap.fetch_reference_tls",
            return_value=(True, material, ""),
        ),

        patch(
            "bot.main.celerity_node_bootstrap.fetch_reference_geo_files",
            return_value=(True, {"geosite_path": "/etc/hysteria/geosite.dat", "geosite": b"geo", "geoip_path": "/etc/hysteria/geoip.dat", "geoip": b"geo"}, ""),
        ),
        patch(
            "bot.main.celerity_node_bootstrap.install_geo_files",
            return_value=(True, ""),
        ),
        patch(
            "bot.main.celerity_node_bootstrap.check_port_443",
            return_value=(True, ""),
        ),
        patch(
            "bot.main.celerity_node_bootstrap.install_shared_tls",
            return_value=(True, material["pin"]),
        ),
        patch(
            "bot.main.celerity_node_bootstrap.verify_installed_pin",
            return_value=(True, material["pin"]),
        ),
        patch("bot.main.celerity_node_bootstrap.save_hysteria_tls_meta_to_server"),
    ]
    for item in patches:
        item.start()
        test.addCleanup(item.stop)


class _Api:
    def __init__(self, setups=None):
        self.updated = None
        self.updates = []
        self.setup_called = False
        self.setups = list(setups or [])
        self.deleted = []
        self.node = dict(_READY_NODE)
        self.exists = True

    def find_node_id_by_ip(self, ip, node_type):
        if self.exists:
            return True, "node-1"
        return False, "missing"

    def create_node(self, body):
        self.exists = True
        return True, {"_id": "node-1"}

    def get_node(self, node_id):
        return True, dict(self.node)

    def delete_node(self, node_id):
        self.deleted.append(node_id)
        return True, None

    def update_node(self, node_id, data):
        self.updated = (node_id, data)
        self.updates.append(data)
        stored = {k: v for k, v in data.items() if k != "initScript"}
        if getattr(self, "drop_obfs", False):
            stored.pop("obfs", None)
        self.node.update(stored)
        return True, data

    def setup_node(self, node_id, data=None, request_timeout=300):
        self.setup_called = True
        if self.setups:
            result = self.setups.pop(0)
            if result[0]:
                self.node["status"] = "online"
            return result
        self.node["status"] = "online"
        return True, {"logs": ["Active: active (running)", "server up and running"]}

    def update_node_config(self, node_id, request_timeout=180):
        return True, {"ok": True}

    def get_node_config(self, node_id, request_timeout=60):
        return True, "obfs:\n  type: salamander\n"


class CelerityActivationTests(SimpleTestCase):
    def setUp(self):
        _patch_hysteria_install(self)

    @patch("bot.main.celerity_node_bootstrap._celerity_group_id", return_value="g1")
    @patch("bot.main.celerity_node_bootstrap.mark_server_c3_activated")
    @patch(
        "bot.main.celerity_node_bootstrap.try_sync_hysteria_tls_meta_after_setup",
        return_value=False,
    )
    def test_missing_pin_does_not_activate(self, _sync, mark, _group):
        api = _Api()
        api.node["status"] = "offline"
        with patch(
            "bot.main.celerity_node_bootstrap.verify_installed_pin",
            return_value=(False, "deadbeef"),
        ):
            ok, detail = bootstrap_celerity_for_server(_Server(), api=api)
        self.assertFalse(ok)
        self.assertIn("pin", detail)
        self.assertTrue(api.setup_called)
        mark.assert_not_called()
        self.assertEqual(api.deleted, [])

    @patch("bot.main.celerity_node_bootstrap._celerity_group_id", return_value="g1")
    @patch("bot.main.celerity_node_bootstrap.mark_server_c3_activated")
    @patch(
        "bot.main.celerity_node_bootstrap.try_sync_hysteria_tls_meta_after_setup",
        return_value=True,
    )
    def test_pin_sync_activates(self, sync, mark, _group):
        api = _Api()
        api.node["status"] = "offline"
        ok, _detail = bootstrap_celerity_for_server(_Server(), api=api)
        self.assertTrue(ok)
        sync.assert_not_called()
        mark.assert_called_once()


class PanelSshInstallTests(SimpleTestCase):
    def setUp(self):
        _patch_hysteria_install(self)

    def test_old_journal_permission_denied_is_not_a_failure_when_service_is_up(self):
        text = (
            "Active: active (running) since Wed 2026-09-30 08:04:00 UTC\n"
            "FATAL failed to load server config tls.key: open /etc/hysteria/key.pem: permission denied\n"
        )
        self.assertFalse(hysteria_restart_looks_failed(text))

    def test_permission_denied_without_running_service_is_a_failure(self):
        text = "FATAL tls.key: open /etc/hysteria/key.pem: permission denied"
        self.assertTrue(hysteria_restart_looks_failed(text))

    def test_pin_line_from_setup_logs(self):
        pin = "3E0CAA6110D55DC28123208EB5495C8D8C881DB3D8371C1E2F87AD0CEECDDB6E"
        found = pin_sha256_from_setup_logs(
            {"logs": ["docker pull", f"HYSTERIA_PIN_SHA256={pin.lower()}"]}
        )
        self.assertEqual(found, pin)

    @patch("bot.main.celerity_node_bootstrap._celerity_group_id", return_value="g1")
    @patch("bot.main.celerity_node_bootstrap.mark_server_c3_activated")
    @patch("bot.main.celerity_node_bootstrap.save_hysteria_tls_meta_to_server")
    @patch("bot.main.celerity_node_bootstrap.try_sync_hysteria_tls_meta_after_setup")
    def test_pin_comes_from_panel_setup_not_local_ssh(self, sync, save, mark, _group):
        pin = "939277F789BD5591EEE7DE7A45CF3B4E801560050D3F0B8C0330C52445F01FCC"
        api = _Api(setups=[
            (True, {"logs": ["MARZBAN_NODE_UP", "Active: active (running)"]}),
        ])
        api.node["status"] = "offline"
        ok, detail = bootstrap_celerity_for_server(
            _Server(),
            api=api,
            init_script="echo MARZBAN_NODE_UP",
        )
        self.assertTrue(ok)
        self.assertIn("MARZBAN_NODE_UP", detail)
        sync.assert_not_called()
        save.assert_called_once()
        self.assertEqual(save.call_args.kwargs["pin"], pin)
        self.assertEqual(save.call_args.kwargs["sni"], "bing.com")
        mark.assert_called_once()
        self.assertTrue(any(item.get("initScript") == "echo MARZBAN_NODE_UP" for item in api.updates))


class _SalamanderApi(_Api):
    def __init__(self, reads):
        super().__init__()
        self.reads = list(reads)
        self.config_calls = 0
        self.node["status"] = "offline"
        self.node.pop("obfs", None)
        self.drop_obfs = True
        if reads and isinstance(reads[0], dict) and reads[0].get("obfs"):
            self.node["obfs"] = reads[0]["obfs"]

    def get_node(self, node_id):
        if self.reads:
            item = self.reads.pop(0)
            if isinstance(item, dict):
                merged = dict(self.node)
                merged.update(item)
                if "obfs" in item:
                    self.node["obfs"] = item["obfs"]
                return True, merged
        return True, dict(self.node)

    def update_node_config(self, node_id, request_timeout=180):
        self.config_calls += 1
        return True, {"ok": True}

    def get_node_config(self, node_id, request_timeout=60):
        body = getattr(self, "config_body", "obfs:\n  type: salamander\n")
        if body is None:
            return False, "config unavailable"
        return True, body


class HysteriaSalamanderTests(SimpleTestCase):
    def setUp(self):
        _patch_hysteria_install(self)

    def test_existing_password_is_kept(self):
        api = _SalamanderApi([
            {"obfs": {"type": "salamander", "password": "keep-me"}},
            {"obfs": {"type": "salamander", "password": "keep-me"}},
        ])
        notes = []
        ok, detail = ensure_hysteria_salamander(api, "node-1", lambda level, msg: notes.append(msg))
        self.assertTrue(ok)
        self.assertEqual(api.updates, [])
        self.assertEqual(api.config_calls, 1)
        self.assertNotIn("keep-me", detail)
        self.assertNotIn("keep-me", " ".join(notes))

    def test_new_password_is_not_logged(self):
        api = _SalamanderApi([
            {},
            {"obfs": {"type": "salamander", "password": "from-panel"}},
            {"obfs": {"type": "salamander", "password": "from-panel"}},
        ])
        notes = []
        ok, detail = ensure_hysteria_salamander(api, "node-1", lambda level, msg: notes.append(msg))
        self.assertTrue(ok)
        self.assertEqual(api.updates[0]["obfs"]["type"], "salamander")
        password = api.updates[0]["obfs"]["password"]
        self.assertEqual(len(password), 16)
        self.assertTrue(password.isalnum())
        self.assertNotIn(password, detail)
        self.assertNotIn(password, " ".join(notes))
        self.assertEqual(api.config_calls, 1)

    @patch(
        "bot.main.celerity_node_bootstrap.save_node_obfs_via_panel",
        return_value=(False, "API Celerity не сохраняет obfs"),
    )
    @patch("bot.main.celerity_node_bootstrap._celerity_group_id", return_value="g1")
    @patch("bot.main.celerity_node_bootstrap.mark_server_c3_activated")
    @patch(
        "bot.main.celerity_node_bootstrap.try_sync_hysteria_tls_meta_after_setup",
        return_value=True,
    )
    def test_role_install_waits_for_confirmed_obfs(self, _sync, mark, _group, form):
        api = _SalamanderApi([{}])
        ok, detail = bootstrap_celerity_for_server(_Server(), api=api, salamander=True)
        self.assertFalse(ok)
        self.assertIn("не сохраняет obfs", detail)
        form.assert_called_once()
        mark.assert_not_called()

        api = _SalamanderApi([
            {},
            {"obfs": {"type": "salamander", "password": "secret-obfs"}},
        ])
        ok, detail = bootstrap_celerity_for_server(_Server(), api=api, salamander=True)
        self.assertTrue(ok)
        self.assertNotIn("secret-obfs", detail)
        mark.assert_called_once()
        self.assertEqual(form.call_count, 1)

    @patch("bot.main.celerity_node_bootstrap._celerity_group_id", return_value="g1")
    @patch("bot.main.celerity_node_bootstrap.mark_server_c3_activated")
    @patch(
        "bot.main.celerity_node_bootstrap.try_sync_hysteria_tls_meta_after_setup",
        return_value=True,
    )
    @patch(
        "bot.main.celerity_node_bootstrap.save_node_obfs_via_panel",
        return_value=(True, "форма панели приняла obfs"),
    )
    def test_panel_form_saves_obfs_when_api_drops_it(self, form, _sync, mark, _group):
        api = _SalamanderApi([{}, {}])

        def _form_saved(node_id, payload, password):
            api.node["obfs"] = {"type": "salamander", "password": "secret-obfs"}
            return True, "форма панели приняла obfs"

        form.side_effect = _form_saved
        notes = []
        ok, detail = bootstrap_celerity_for_server(
            _Server(),
            api=api,
            salamander=True,
            log_fn=lambda level, msg: notes.append(msg),
        )
        self.assertTrue(ok)
        form.assert_called_once()
        posted_password = form.call_args.args[2]
        self.assertTrue(posted_password)
        self.assertNotIn(posted_password, detail)
        self.assertNotIn(posted_password, " ".join(notes))
        self.assertNotIn("secret-obfs", " ".join(notes))
        mark.assert_called_once()
        story = "\n".join(notes)
        self.assertLess(story.index("Шаг 3."), story.index("Шаг 7."))

    @patch("bot.main.celerity_node_bootstrap._celerity_group_id", return_value="g1")
    @patch("bot.main.celerity_node_bootstrap.mark_server_c3_activated")
    @patch(
        "bot.main.celerity_node_bootstrap.try_sync_hysteria_tls_meta_after_setup",
        return_value=True,
    )
    def test_install_stops_when_built_config_has_no_salamander(self, _sync, mark, _group):
        api = _SalamanderApi([
            {"obfs": {"type": "salamander", "password": "keep-me"}},
        ])
        api.config_body = "listen: :443\n"
        ok, detail = bootstrap_celerity_for_server(_Server(), api=api, salamander=True)
        self.assertFalse(ok)
        self.assertIn("Salamander", detail)
        self.assertNotIn("keep-me", detail)
        mark.assert_not_called()
        self.assertTrue(any(item.get("portRange") == "443" for item in api.updates))

    @patch("bot.main.celerity_node_bootstrap._celerity_group_id", return_value="g1")
    @patch("bot.main.celerity_node_bootstrap.mark_server_c3_activated")
    @patch("bot.main.celerity_node_bootstrap.save_hysteria_tls_meta_to_server")
    @patch(
        "bot.main.celerity_node_bootstrap.try_sync_hysteria_tls_meta_after_setup",
        return_value=True,
    )
    def test_key_permission_denied_switches_service_to_root_and_continues(
        self, _sync, _save_pin, mark, _group
    ):
        api = _SalamanderApi([
            {"obfs": {"type": "salamander", "password": "keep-me"}},
        ])
        api.setups = [
            (False, {"logs": [
                "FATAL failed to load server config tls.key: open /etc/hysteria/key.pem: permission denied",
                "Active: failed",
            ]}),
            (True, {"logs": [
                "Active: active (running)",
                "HYSTERIA_KEY_READABLE",
                "HYSTERIA_PIN_SHA256=" + ("ab" * 32),
            ]}),
        ]
        ok, detail = bootstrap_celerity_for_server(_Server(), api=api, salamander=True)
        self.assertTrue(ok)
        self.assertNotIn("keep-me", detail)
        mark.assert_called_once()
        self.assertEqual(api.setups, [])

    def test_generated_config_requires_salamander_line(self):
        self.assertTrue(generated_config_has_salamander("obfs:\n  type: salamander\n"))
        self.assertTrue(generated_config_has_salamander("type: salamander  # obfs"))
        self.assertTrue(generated_config_has_salamander({"config": "obfs:\n  type: salamander\n"}))
        self.assertFalse(generated_config_has_salamander("# type: salamander\nlisten: :443\n"))


class MarzbanWaitTests(SimpleTestCase):
    def test_timeout_and_busy_count_as_pending(self):
        self.assertTrue(setup_response_pending("setup_node: Read timed out"))
        self.assertTrue(setup_response_pending("Node is busy: Node setup is running"))
        self.assertFalse(setup_response_pending("MARZBAN_NODE_NOT_RUNNING"))

    @patch("bot.main.celerity_node_bootstrap.time.sleep")
    @patch("bot.main.celerity_node_bootstrap.run_setup_init_script")
    def test_wait_retries_while_setup_is_busy(self, run_setup, sleep):
        run_setup.side_effect = [
            (False, "setup_node: Node is busy: Node setup is running", "n1"),
            (True, "MARZBAN_NODE_UP", "n1"),
        ]
        ok, detail, node_id = wait_for_marzban_node(
            _Server(),
            api=object(),
            attempts=3,
            pause_seconds=1,
        )
        self.assertTrue(ok)
        self.assertIn("MARZBAN_NODE_UP", detail)
        self.assertEqual(node_id, "n1")
        sleep.assert_called_once()


class PanelFormTests(SimpleTestCase):
    def test_form_keeps_groups_and_does_not_send_ssh_password(self):
        fields = dict(obfs_form_fields(
            {
                "name": "DE-1",
                "ip": "203.0.113.10",
                "sni": "bing.com",
                "groups": ["group-1"],
                "ssh": {"password": "ssh-secret"},
                "initScript": "ufw allow 22/tcp",
            },
            "obfs-secret",
        ))
        self.assertEqual(fields["obfs.type"], "salamander")
        self.assertEqual(fields["obfs.password"], "obfs-secret")
        self.assertEqual(fields["sni"], "bing.com")
        self.assertIn(("groups", "group-1"), obfs_form_fields(
            {"name": "DE-1", "groups": ["group-1"]},
            "obfs-secret",
        ))
        self.assertNotIn("ssh.password", fields)
        self.assertNotIn("ssh-secret", fields.values())
        acl_fields = obfs_form_fields(
            {
                "name": "DE-1",
                "groups": ["group-1"],
                "acl": {"geosite": "/etc/hysteria/geosite.dat"},
                "aclRules": ["reject(geoip:cn)", "direct(all)"],
            },
            "obfs-secret",
        )
        acl_map = dict(acl_fields)
        self.assertEqual(acl_map["acl.geosite"], "/etc/hysteria/geosite.dat")
        self.assertIn("reject(geoip:cn)", acl_map["acl.inlineRules"])
        self.assertEqual(acl_map["portRange"], "443")

    @override_settings(
        C3CELERYTY_API_ENDPOINT="https://panel.example/api",
        CELERITY_PANEL_USERNAME="admin",
        CELERITY_PANEL_PASSWORD="panel-secret",
    )
    def test_login_and_form_post_do_not_return_the_obfs_password(self):
        reset_panel_session_cache()
        session = _FormSession()
        with patch("bot.main.celerity_panel_form.requests.Session", return_value=session):
            ok, detail = save_node_obfs_via_panel(
                "node-1",
                {"name": "DE-1", "ip": "203.0.113.10", "groups": ["group-1"]},
                "obfs-secret",
            )
        self.assertTrue(ok)
        self.assertNotIn("obfs-secret", detail)
        self.assertNotIn("panel-secret", detail)
        form_post = session.posts[1]
        self.assertIn("/panel/nodes/node-1", form_post[0])
        posted = dict(form_post[2])
        self.assertEqual(posted["obfs.password"], "obfs-secret")
        self.assertEqual(posted["groups"], "group-1")
        reset_panel_session_cache()

    @override_settings(
        C3CELERYTY_API_ENDPOINT="https://panel.example/api",
        CELERITY_PANEL_USERNAME="admin",
        CELERITY_PANEL_PASSWORD="panel-secret",
    )
    def test_form_redirect_with_error_is_not_success(self):
        reset_panel_session_cache()
        session = _FormSession(error="Имя обязательно")
        with patch("bot.main.celerity_panel_form.requests.Session", return_value=session):
            ok, detail = save_node_obfs_via_panel(
                "node-1",
                {"name": "DE-1", "ip": "203.0.113.10", "groups": ["group-1"]},
                "obfs-secret",
            )
        self.assertFalse(ok)
        self.assertIn("Имя обязательно", detail)
        self.assertNotIn("obfs-secret", detail)
        reset_panel_session_cache()


class _FormSession:
    def __init__(self, error=""):
        self.posts = []
        self.error = error

    def post(self, url, json=None, data=None, timeout=None, allow_redirects=True):
        self.posts.append((url, json, data))
        response = _FormResponse()
        response.status_code = 200
        response.url = url
        if self.error and data is not None:
            response.url = url + "?error=" + self.error.replace(" ", "%20")
        response.payload = {"success": True}
        return response


class _FormResponse:
    status_code = 200
    url = ""
    payload = None

    def json(self):
        return self.payload or {}
