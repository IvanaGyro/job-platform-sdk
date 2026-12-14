"""P0-07 official 104 PDA BFF certificate link operations (unit tests)."""
import asyncio
from copy import deepcopy
import unittest

from httpx import ASGITransport, AsyncClient
from job_platforms.core.errors import (
    ConflictError, UnsupportedWrite, VerificationError,
)
from job_platforms.http_api import create_app
from job_platforms.providers.tw104.auth import AuthConfig
from job_platforms.providers.tw104.client import Resume104Client
from job_platforms.providers.tw104.certificate_connection_records import (
    linked_certificate_ids, verify_certificate_association,
    verify_certificate_sidebar_transition,
)
from job_platforms.providers.tw104.transport import BrowserResponse

TOKEN = "synthetic-certification-bearer-000000000001"
UUID_1 = "11111111-1111-4111-8111-111111111111"
UUID_2 = "22222222-2222-4222-8222-222222222222"

BASE = {
    "resume": {"vno": "synthetic"}, "resumeTimestamp": 100,
    "bio": {"formData": {"bio": {"chi": "Unchanged", "eng": ""}}},
    "sidebar": [{"id": "info", "completed": True}, {"id": "bio"}, {"id": "certificate"}],
    "certificate": {"formData": {
        "themeChoose": {"selectedTheme": {"value": 1, "text": "Theme"}},
        "certificate": {"certifications": [], "certificates": [], "others": "Synthetic"},
    }},
}

EMPTY_CERT_BASE = {
    "resume": {"vno": "synthetic"}, "resumeTimestamp": 200,
    "bio": {"formData": {"bio": {"chi": "Unchanged", "eng": ""}}},
    "sidebar": [{"id": "info", "completed": True}, {"id": "bio"}],
    "certificate": {"formData": {}, "success": True},
}


def groups(ids):
    return ([{"category": "更多資格認證", "items": [{"id": n, "name": "Synthetic"} for n in ids]}]
            if ids else [])


class FakeCertTransport:
    def __init__(self, owner, *, owned=(11, 22, UUID_1, UUID_2), fail=False, collateral=False):
        self.owner = owner
        self.owned = list(owned)
        self.calls = []
        self.fail = fail
        self.collateral = collateral

    async def get_json(self, path, *, params=None):
        if path == "/api/certifications":
            return {"data": [{"id": i, "name": "Synthetic"} for i in self.owned], "metadata": {}}
        raise AssertionError(f"Unexpected GET {path}")

    async def request(self, method, path, *, params=None, json_data=None, **kwargs):
        self.calls.append({"method": method, "path": path, "json": deepcopy(json_data)})
        if self.fail:
            raise VerificationError(
                "104 HTTP write outcome unknown; inspect before retrying"
            )
        currently = set(linked_certificate_ids(self.owner.doc))
        if method == "PUT" and path == "/api/user-resumes/synthetic/certifications":
            ids = json_data["certIds"]
            assert set(ids) <= set(self.owned)
            new_ids = ids
            was_empty = self.owner.doc["certificate"]["formData"] == {}
            if was_empty:
                self.owner.doc["certificate"]["formData"] = {
                    "themeChoose": {"selectedTheme": {"value": 1, "text": "列表式"}},
                    "certificate": {"others": "", "certifications": groups(new_ids)},
                }
                if not any(r.get("id") == "certificate" for r in self.owner.doc["sidebar"]):
                    self.owner.doc["sidebar"].append({"id": "certificate"})
            else:
                self.owner.doc["certificate"]["formData"]["certificate"]["certifications"] = groups(new_ids)
        elif method == "DELETE" and path.startswith("/api/user-resumes/synthetic/certifications/"):
            raw_id = path.rsplit("/", 1)[-1]
            rec_id = int(raw_id) if raw_id.isdecimal() else raw_id
            assert rec_id in currently
            remaining = [i for i in currently if i != rec_id]
            others = self.owner.doc["certificate"]["formData"]["certificate"]["others"]
            if not remaining and others == "":
                self.owner.doc["certificate"]["formData"] = {}
                self.owner.doc["sidebar"] = [
                    r for r in self.owner.doc["sidebar"] if r.get("id") != "certificate"
                ]
            else:
                self.owner.doc["certificate"]["formData"]["certificate"]["certifications"] = groups(remaining)
        else:
            raise AssertionError(f"Unexpected {method} {path}")
        self.owner.doc["resumeTimestamp"] += 1
        if self.collateral:
            self.owner.doc["bio"]["formData"]["bio"]["chi"] = "Corrupted"
        return BrowserResponse(status=204, content_type="", data=None)


class Client(Resume104Client):
    def __init__(self, *, doc=BASE, fail=False, collateral=False):
        self.doc = deepcopy(doc)
        self.transport = FakeCertTransport(self, fail=fail, collateral=collateral)
        self._write_lock = asyncio.Lock()

    async def get_resume(self, resume_id):
        assert resume_id == "synthetic"
        return deepcopy(self.doc)


class P007ApiTests(unittest.IsolatedAsyncioTestCase):
    def test_grouped_native_get_id_shape(self):
        doc = deepcopy(BASE)
        doc["certificate"]["formData"]["certificate"]["certifications"] = groups([UUID_1, 22])
        self.assertEqual(linked_certificate_ids(doc), {UUID_1, 22})
        self.assertEqual(linked_certificate_ids(EMPTY_CERT_BASE), set())
        for bad in (
            [{"category": 1, "items": [{"id": True}]}],
            [{"category": 1, "items": [{"id": 11}, {"id": 11}]}],
            [{"category": 1, "items": ["11"]}],
            [{"category": 1}],
            [{"category": None, "items": []}],
        ):
            with self.subTest(bad=bad), self.assertRaises(UnsupportedWrite):
                doc["certificate"]["formData"]["certificate"]["certifications"] = bad
                linked_certificate_ids(doc)

    def test_linked_state_verifier_preserves_existing_other_fields(self):
        before = deepcopy(BASE)
        after = deepcopy(BASE)
        after["certificate"]["formData"]["certificate"]["certifications"] = groups([UUID_1])
        self.assertTrue(verify_certificate_association(
            before, after, desired_ids=frozenset({UUID_1}),
        ))
        after["certificate"]["formData"]["certificate"]["certificates"] = [
            {"name": "Unexpected other certificate"}
        ]
        self.assertFalse(verify_certificate_association(
            before, after, desired_ids=frozenset({UUID_1}),
        ))
        after["certificate"]["formData"]["certificate"]["certificates"] = []
        after["certificate"]["formData"]["certificate"]["others"] = "Overwritten"
        self.assertFalse(verify_certificate_association(
            before, after, desired_ids=frozenset({UUID_1}),
        ))

    async def test_official_api_connect_then_disconnect_and_restore(self):
        client = Client()
        expected = 100
        for action, ids, record_id, target in (
            ("connect", [11], None, {11}),
            ("connect", [11, 22], None, {11, 22}),
            ("disconnect", None, 22, {11}),
            ("disconnect", None, 11, set()),
        ):
            with self.subTest(action=action, target=target):
                result = await client.mutate_certificate_connections(
                    "synthetic", action, ids=ids, record_id=record_id,
                    expected_timestamp=expected,
                )
                self.assertTrue(result["verified"])
                self.assertEqual(result["source"], "official_104_api")
                self.assertEqual(result["linked_count"], len(target))
                self.assertEqual(linked_certificate_ids(client.doc), target)
                self.assertNotIn("11", str(result))
                expected += 1
        self.assertEqual(client.doc["certificate"], BASE["certificate"])
        self.assertEqual(client.doc["bio"], BASE["bio"])
        self.assertEqual(len(client.transport.calls), 4)

    async def test_empty_block_uuid_connect_disconnect_and_sidebar_restore(self):
        client = Client(doc=EMPTY_CERT_BASE)
        connected = await client.mutate_certificate_connections(
            "synthetic", "connect", ids=[UUID_1], expected_timestamp=200,
        )
        self.assertTrue(connected["verified"])
        self.assertEqual(linked_certificate_ids(client.doc), {UUID_1})
        self.assertEqual(client.doc["sidebar"][-1], {"id": "certificate"})

        disconnected = await client.mutate_certificate_connections(
            "synthetic", "disconnect", record_id=UUID_1, expected_timestamp=201,
        )
        self.assertTrue(disconnected["verified"])
        self.assertEqual(client.doc["certificate"], EMPTY_CERT_BASE["certificate"])
        self.assertEqual(client.doc["sidebar"], EMPTY_CERT_BASE["sidebar"])

    def test_sidebar_transition_rejects_unexpected_changes(self):
        before = deepcopy(EMPTY_CERT_BASE)
        after = deepcopy(EMPTY_CERT_BASE)
        after["certificate"]["formData"] = {
            "themeChoose": {"selectedTheme": {"value": 1, "text": "列表式"}},
            "certificate": {"others": "", "certifications": groups([UUID_1])},
        }
        after["sidebar"] = [{"id": "info", "completed": True}, {"id": "certificate"}]
        self.assertFalse(verify_certificate_sidebar_transition(before, after))

    async def test_prewrite_strict_validation_and_stale_guard(self):
        for action, fields, issue in (
            ("connect", {"ids": []}, UnsupportedWrite),
            ("connect", {"ids": [11, 11]}, UnsupportedWrite),
            ("connect", {"ids": [True]}, UnsupportedWrite),
            ("connect", {"ids": list(range(1, 22))}, UnsupportedWrite),
            ("connect", {"ids": [11], "record_id": 11}, UnsupportedWrite),
            ("disconnect", {"record_id": 11}, UnsupportedWrite),
            ("disconnect", {"ids": [11], "record_id": 11}, UnsupportedWrite),
            ("clear_all", {}, UnsupportedWrite),
        ):
            client = Client()
            with self.subTest(action=action, fields=fields):
                with self.assertRaises(issue):
                    await client.mutate_certificate_connections(
                        "synthetic", action, expected_timestamp=100, **fields,
                    )
                self.assertEqual(client.transport.calls, [])
        client = Client()
        with self.assertRaises(ConflictError):
            await client.mutate_certificate_connections(
                "synthetic", "connect", ids=[11], expected_timestamp=101,
            )
        self.assertEqual(client.transport.calls, [])

    async def test_ambiguous_action_never_retried(self):
        client = Client(fail=True)
        with self.assertRaises(VerificationError):
            await client.mutate_certificate_connections(
                "synthetic", "connect", ids=[11], expected_timestamp=100,
            )
        self.assertEqual(len(client.transport.calls), 1)

    async def test_collateral_resume_mutation_is_not_verified(self):
        client = Client(collateral=True)
        with self.assertRaises(VerificationError):
            await client.mutate_certificate_connections(
                "synthetic", "connect", ids=[11], expected_timestamp=100,
            )
        self.assertEqual(len(client.transport.calls), 1)


class P007HTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = create_app(
            AuthConfig("unused", "unused"), api_token=TOKEN,
            allow_experimental_writes=True,
        )
        self.client = Client()
        self.app.state.client = self.client
        self.app.state.action_lock = asyncio.Lock()
        self.app.state.idempotency_results = {}
        self.http = AsyncClient(
            transport=ASGITransport(app=self.app), base_url="http://local.invalid",
        )
        await self.http.__aenter__()

    async def asyncTearDown(self):
        await self.http.__aexit__(None, None, None)

    def headers(self, key="synthetic-cert-association-0001", revision="100"):
        return {
            "Authorization": "Bearer " + TOKEN,
            "If-Match": revision,
            "Idempotency-Key": key,
        }

    async def test_http_connect_disconnect_and_idempotency(self):
        url = "/v1/tw104/resumes/synthetic/certificate-links"
        unauth = await self.http.put(url, json={"ids": [UUID_1]})
        first = await self.http.put(url, json={"ids": [UUID_1]}, headers=self.headers())
        replay = await self.http.put(url, json={"ids": [UUID_1]}, headers=self.headers())
        collision = await self.http.put(url, json={"ids": [UUID_2]}, headers=self.headers())
        delete = await self.http.delete(url + "/" + UUID_1, headers=self.headers(
            "synthetic-cert-disconnect-0001", "101",
        ))
        self.assertEqual(
            (unauth.status_code, first.status_code, replay.status_code,
             collision.status_code, delete.status_code),
            (401, 200, 200, 409, 200),
        )
        self.assertEqual(first.json()["linked_count"], 1)
        self.assertEqual(len(self.client.transport.calls), 2)
        self.assertEqual(self.client.doc["certificate"], BASE["certificate"])

    async def test_preflight_invalid_and_stale_do_not_reserve(self):
        url = "/v1/tw104/resumes/synthetic/certificate-links"
        missing = await self.http.put(url, json={"ids": [11]}, headers={
            "Authorization": "Bearer " + TOKEN,
        })
        invalid = await self.http.put(url, json={"ids": [True]},
                                      headers=self.headers("synthetic-cert-invalid-0001"))
        stale = await self.http.put(url, json={"ids": [11]},
                                    headers=self.headers("synthetic-cert-stale-00001", "99"))
        self.assertEqual((missing.status_code, invalid.status_code, stale.status_code),
                         (428, 422, 412))
        self.assertEqual(self.client.transport.calls, [])
        self.assertEqual(self.app.state.idempotency_results, {})

    async def test_ambiguous_result_replay_blocked(self):
        self.client = Client(fail=True)
        self.app.state.client = self.client
        url = "/v1/tw104/resumes/synthetic/certificate-links"
        headers = self.headers("synthetic-cert-indeterminate-0001")
        first = await self.http.put(url, json={"ids": [11]}, headers=headers)
        second = await self.http.put(url, json={"ids": [11]}, headers=headers)
        self.assertEqual((first.status_code, second.status_code), (409, 409))
        self.assertEqual(len(self.client.transport.calls), 1)

    async def test_disabled_writer_uses_no_site_calls(self):
        app = create_app(AuthConfig("unused", "unused"), api_token=TOKEN,
                         allow_experimental_writes=False)
        app.state.client = Client()
        app.state.action_lock = asyncio.Lock()
        app.state.idempotency_results = {}
        async with AsyncClient(transport=ASGITransport(app=app),
                               base_url="http://local.invalid") as http:
            result = await http.put(
                "/v1/tw104/resumes/synthetic/certificate-links",
                json={"ids": [11]}, headers=self.headers(),
            )
        self.assertEqual(result.status_code, 501)
        self.assertEqual(app.state.client.transport.calls, [])


class P007CLITests(unittest.IsolatedAsyncioTestCase):
    async def test_cli_dispatch_and_unknown_confirmation(self):
        import argparse
        from contextlib import redirect_stdout, redirect_stderr
        import io
        import json
        from pathlib import Path
        import tempfile
        from unittest.mock import patch
        from job_platforms.cli import _parser, _run

        class Browser:
            page = object()
            async def __aenter__(self):
                return self
            async def __aexit__(self, *_):
                return False

        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "synthetic-private-cert-ids.json"
            source.write_text(json.dumps([UUID_1]), encoding="utf-8")
            client = Client()
            argv = [
                "certificate-links", "synthetic", "connect",
                "--ids-file", str(source), "--if-match", "100",
                "--confirm", "experimental-certificate-association-write",
            ]
            with patch("job_platforms.cli.AuthConfig.from_env",
                       return_value=argparse.Namespace(headless=False)), \
                 patch("job_platforms.cli.FreshBrowserSession", return_value=Browser()), \
                 patch("job_platforms.cli.Resume104Client", return_value=client):
                with redirect_stdout(io.StringIO()) as out:
                    await _run(_parser().parse_args(argv))
            result = json.loads(out.getvalue())
            self.assertTrue(result["verified"])
            self.assertEqual(client.transport.calls[0]["method"], "PUT")
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                _parser().parse_args(argv[:-1] + ["unknown-confirmation"])
