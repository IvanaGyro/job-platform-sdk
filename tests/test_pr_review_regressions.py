"""Regression tests for PR #1 review findings."""
from __future__ import annotations

import asyncio
import unittest
from copy import deepcopy

from job_platforms.core.errors import (
    PartialWriteError,
    UnsupportedWrite,
    UpstreamError,
    VerificationError,
)
from job_platforms.providers.tw104.batch_edit import apply_native_batch, validate_batch_steps
from job_platforms.providers.tw104.client import Resume104Client
from job_platforms.providers.tw104.custom_rich_records import (
    is_custom_same_type_image_replacement,
    rich_operation_body,
    verify_rich_mutation,
)
from job_platforms.providers.tw104.patch_verification import verify_untouched_blocks
from job_platforms.providers.tw104.project_records import (
    is_project_same_type_media_replacement,
    project_operation_body,
    verify_project_operation,
)
from job_platforms.providers.tw104.transport import BrowserResponse

PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


class PrReviewRegressionTests(unittest.TestCase):
    def test_project_same_type_image_replacement_rejects_unchanged_and_marks_unverified(self):
        before = {
            "resumeTimestamp": 1760000100,
            "sidebar": [],
            "project": {
                "formData": {
                    "themeChoose": {"selectedTheme": {"text": "One", "value": 1, "name": "ProjectTheme1Column"}},
                    "projects": [{
                        "name": "Proj A",
                        "duration": {"startYear": "2024", "startMonth": 1, "endYear": "2024", "endMonth": 2},
                        "isInProgress": [],
                        "introduction": "Intro",
                        "url": "",
                        "img": {
                            "type": 1,
                            "fileId": "$$:v1:oldTok",
                            "url": "/profile/images/oldTok.png",
                            "thumbnailStatus": "",
                            "thumbnailUrl": "",
                        },
                        "sort": 1,
                    }],
                },
            },
        }
        body = project_operation_body(
            before, "update", position=1,
            changes={"media": {"type": "image", "content_base64": PNG_B64, "ext": "png"}},
        )
        self.assertTrue(is_project_same_type_media_replacement(before, "update", body=body, position=1))
        # Identical unchanged read-back must NOT pass verification.
        self.assertFalse(verify_project_operation(before, deepcopy(before), "update", body=body, position=1))

        # Updated read-back passes structural check, but mutate_project marks verified=False.
        after = deepcopy(before)
        after["resumeTimestamp"] = 1760000101
        after["project"]["formData"]["projects"][0]["img"]["fileId"] = "$$:v1:newTok"
        after["project"]["formData"]["projects"][0]["img"]["url"] = "/profile/images/newTok.png"
        self.assertTrue(verify_project_operation(before, after, "update", body=body, position=1))

        class FakeTx:
            def __init__(self):
                self.doc = deepcopy(before)

            async def get_json(self, path, *, params=None):
                return {"data": {**deepcopy(self.doc), "resume": {"vno": "abc12345"}}}

            async def request(self, method, path, **kw):
                self.doc = deepcopy(after)
                return BrowserResponse(status=200, content_type="application/json", data={"data": {}})

        client = Resume104Client(None, transport=FakeTx())
        res = asyncio.run(client.mutate_project(
            "abc12345", "update", position=1, expected_timestamp=1760000100,
            changes={"media": {"type": "image", "content_base64": PNG_B64, "ext": "png"}},
        ))
        self.assertTrue(res["persisted"])
        self.assertFalse(res["verified"])
        self.assertTrue(res["metadata_verified"])
        self.assertFalse(res["media_content_verified"])

    def test_custom_same_type_image_replacement_rejects_unchanged_and_marks_unverified(self):
        before = {
            "resumeTimestamp": 1760000100,
            "sidebar": [{"id": "custom1"}],
            "custom1": {
                "formData": {
                    "themeChoose": {"selectedTheme": {"text": "IMAGE", "value": 4, "name": "CustomThemeImage"}},
                    "custom": {
                        "name": "Gallery",
                        "sort": 1,
                        "content": [{
                            "duration": {"startYear": "", "startMonth": "", "endYear": "", "endMonth": ""},
                            "isInProgress": [],
                            "introduction": "",
                            "url": "",
                            "file": [
                                {"type": 1, "fileId": "$$:v1:img1", "url": "/profile/images/img1.png", "thumbnailStatus": "", "thumbnailUrl": ""},
                                {"type": 0, "fileId": "", "url": "", "thumbnailStatus": "", "thumbnailUrl": ""},
                            ],
                        }],
                    },
                },
            },
        }
        body = rich_operation_body(
            before, "update", slot=1,
            contents=[{"media": {"type": "image", "content_base64": PNG_B64, "ext": "png"}}],
        )
        self.assertTrue(is_custom_same_type_image_replacement(before, "update", slot=1, body=body))
        # Unchanged read-back must fail.
        self.assertFalse(verify_rich_mutation(before, deepcopy(before), "update", slot=1, body=body))

        after = deepcopy(before)
        after["resumeTimestamp"] = 1760000101
        after["custom1"]["formData"]["custom"]["content"][0]["file"][0]["fileId"] = "$$:v1:img2"
        after["custom1"]["formData"]["custom"]["content"][0]["file"][0]["url"] = "/profile/images/img2.png"

        class FakeTx:
            def __init__(self):
                self.doc = deepcopy(before)

            async def get_json(self, path, *, params=None):
                return {"data": {**deepcopy(self.doc), "resume": {"vno": "abc12345"}}}

            async def request(self, method, path, **kw):
                self.doc = deepcopy(after)
                return BrowserResponse(status=200, content_type="application/json", data={"data": {}})

        client = Resume104Client(None, transport=FakeTx())
        res = asyncio.run(client.mutate_custom_rich(
            "abc12345", "update", slot=1, expected_timestamp=1760000100,
            contents=[{"media": {"type": "image", "content_base64": PNG_B64, "ext": "png"}}],
        ))
        self.assertTrue(res["persisted"])
        self.assertFalse(res["verified"])
        self.assertTrue(res["metadata_verified"])
        self.assertFalse(res["media_content_verified"])

    def test_batch_rejects_project_media_and_certificate_association_writes(self):
        with self.assertRaises(UnsupportedWrite):
            validate_batch_steps([{
                "type": "record", "section": "project", "action": "update", "position": 1,
                "changes": {"media": {"type": "link", "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}},
            }])
        with self.assertRaises(UnsupportedWrite):
            validate_batch_steps([{
                "type": "patch",
                "operations": [{
                    "op": "replace",
                    "path": "/certificate/formData/certificate/certificates",
                    "value": [{"id": 1}],
                }],
            }])

    def test_batch_preserves_completed_step_before_post_check_failure(self):
        class FakeClient:
            def __init__(self):
                self.gets = 0

            def _version(self, rid):
                return str(rid)

            def _edit_timestamp(self, doc):
                return doc["resumeTimestamp"]

            async def get_resume(self, version):
                self.gets += 1
                if self.gets == 1:
                    return {"resumeTimestamp": 1760000100}
                raise UpstreamError("/profile/ajax/resumeByBlock", 502)

            async def mutate_skill(self, *a, **kw):
                return {"persisted": True, "verified": True}

        with self.assertRaises(PartialWriteError) as ctx:
            asyncio.run(apply_native_batch(
                FakeClient(), "abc12345",
                [{"type": "record", "section": "skill", "action": "update", "position": 1, "changes": {"name": "Py"}}],
                expected_timestamp=1760000100,
            ))
        self.assertEqual(ctx.exception.verified_sections, ["1:skill.update"])

    def test_verify_untouched_blocks_protects_custom_and_normalizes_custom_image_tokens(self):
        base = {
            "custom": {"formData": {"themeChoose": {"selectedTheme": {"value": 1}}}},
            "custom2": {
                "formData": {
                    "custom": {
                        "name": "Sibling",
                        "content": [{
                            "file": [{
                                "type": 1,
                                "fileId": "$$:v1:tokA",
                                "url": "/profile/images/tokA.png",
                            }],
                        }],
                    },
                },
            },
        }
        # Collateral mutation of aggregate `custom` must fail.
        corrupted = deepcopy(base)
        corrupted["custom"]["formData"]["themeChoose"]["selectedTheme"]["value"] = 2
        self.assertFalse(verify_untouched_blocks(base, corrupted, changed="skill"))

        # Rotating signed tokens on untouched custom2 image must pass.
        rotated = deepcopy(base)
        rotated["custom2"]["formData"]["custom"]["content"][0]["file"][0]["fileId"] = "$$:v1:tokB"
        rotated["custom2"]["formData"]["custom"]["content"][0]["file"][0]["url"] = "/profile/images/tokB.png"
        self.assertTrue(verify_untouched_blocks(base, rotated, changed="custom1"))


class NovemberReviewRegressionsTests(unittest.TestCase):
    """Regression coverage for all 17 November Codex PR #1 review comments."""

    def test_job_condition_rejects_numeric_custom_year(self):
        from test_job_condition import BASE as JC_SAMPLE
        from job_platforms.providers.tw104.job_condition import job_condition_request_body

        doc = deepcopy(JC_SAMPLE)
        jc = doc["jobCondition"]["formData"]["jobCondition"]
        jc["onBoardDate"] = {"text": "Custom", "value": -1}
        jc["customOnBoardDate"]["year"] = 2027
        with self.assertRaises(UnsupportedWrite):
            job_condition_request_body(doc)

    def test_job_condition_verification_normalizes_cleared_conditional_fields(self):
        from test_job_condition import BASE as JC_SAMPLE
        from job_platforms.providers.tw104.writers import section_data

        desired_doc = deepcopy(JC_SAMPLE)
        jc = desired_doc["jobCondition"]["formData"]["jobCondition"]
        # Switching salary to non-custom without manually clearing custom salary fields
        jc["salary"] = {"text": "Negotiable", "value": 1}
        jc["salaryOfHours"] = 300
        jc["salaryOfMonth"] = {"unitOfTenThousand": {"value": 8}, "unitOfThousand": {"value": 5}}
        jc["salariesOfYear"] = {"value": 14}
        jc["onBoardDate"] = {"text": "After offer", "value": 1}
        jc["customOnBoardDate"] = {"year": "2027", "month": {"value": 5}, "date": {"value": 1}}

        readback_doc = deepcopy(desired_doc)
        rb_jc = readback_doc["jobCondition"]["formData"]["jobCondition"]
        rb_jc["salaryOfHours"] = ""
        rb_jc["salaryOfMonth"] = {"unitOfTenThousand": "", "unitOfThousand": ""}
        rb_jc["salariesOfYear"] = ""
        rb_jc["customOnBoardDate"] = {"year": "", "month": "", "date": ""}

        self.assertEqual(
            section_data(desired_doc, "jobCondition"),
            section_data(readback_doc, "jobCondition"),
        )

    def test_info_verification_normalizes_cleared_conditional_fields(self):
        from test_info_fields import BASE as INFO_SAMPLE
        from job_platforms.providers.tw104.writers import section_data

        desired_doc = deepcopy(INFO_SAMPLE)
        base = desired_doc["info"]["formData"]["info"]
        base["military"] = {"text": "Exempt", "value": 3}
        base["honoraryDischargeYear"] = "2020"
        base["honoraryDischargeMonth"] = {"text": "05", "value": 5}
        base["personalLink1Url"] = ""
        base["personalLink1Type"] = {"text": "GitHub", "value": 1}

        readback_doc = deepcopy(desired_doc)
        rb_base = readback_doc["info"]["formData"]["info"]
        rb_base["honoraryDischargeYear"] = ""
        rb_base["honoraryDischargeMonth"] = ""
        rb_base["personalLink1Type"] = ""

        self.assertEqual(
            section_data(desired_doc, "info"),
            section_data(readback_doc, "info"),
        )

    def test_auth_stops_proxy_fallback_on_explicit_cloudflare_challenge(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from job_platforms.core.errors import AuthenticationRequired
        from job_platforms.providers.tw104.auth import (
            AuthConfig, FreshBrowserSession, _PreloginFailure,
        )

        attempts = []

        class FakePage:
            def on(self, *args, **kwargs):
                pass
            async def goto(self, *args, **kwargs):
                raise _PreloginFailure("cloudflare_challenge", 403, "challenge")

        class FakeContext:
            pages = []
            async def new_page(self):
                return FakePage()
            async def close(self):
                pass

        class FakeChromium:
            async def launch_persistent_context(self, *args, **kwargs):
                attempts.append(kwargs.get("proxy", {}).get("server"))
                return FakeContext()

        class FakePW:
            chromium = FakeChromium()

        class FakePWManager:
            async def start(self):
                return FakePW()

        import sys
        import types

        fake_pw_mod = types.ModuleType("playwright.async_api")
        fake_pw_mod.async_playwright = lambda: FakePWManager()
        fake_pw_pkg = types.ModuleType("playwright")
        fake_pw_pkg.async_api = fake_pw_mod

        with tempfile.TemporaryDirectory() as tmp:
            creds = Path(tmp) / "creds.txt"
            proxies = Path(tmp) / "proxies.txt"
            creds.write_text(
                "A=user@example.invalid\nP=secret\n"
                "ISSUE_DATE=2020-01-01\nISSUE_LOCATION=Taipei\nISSUE_METHOD=Initial\n",
                encoding="utf-8",
            )
            proxies.write_text(
                "198.51.100.1:8080:u1:p1\n198.51.100.2:8080:u2:p2\n",
                encoding="utf-8",
            )
            cfg = AuthConfig(str(creds), str(proxies), proxy_priority=(1, 2))
            session = FreshBrowserSession(cfg)
            session._pw = FakePW()
            with self.assertRaises(AuthenticationRequired):
                asyncio.run(session.open())
        # Must stop immediately after proxy 1 hits explicit cf-mitigated: challenge.
        self.assertEqual(len(attempts), 1)
        self.assertEqual(len(session.prelogin_diagnostics), 1)
        self.assertEqual(session.prelogin_diagnostics[0].cloudflare, "challenge")

    def test_portfolio_verifiers_detect_surviving_metadata_mutations(self):
        from test_portfolio_records import POPULATED, SECOND, LINK
        from job_platforms.providers.tw104.portfolio_records import (
            portfolio_link_fields,
            verify_portfolio_delete,
            verify_portfolio_link_create,
        )

        # Surviving metadata mutation (crawler flipped) must fail delete verification.
        after_del = deepcopy(POPULATED)
        after_del["portfolio"]["formData"]["portfolios"] = [{**deepcopy(SECOND), "sort": 1}]
        after_del["portfolio"]["formData"]["portfolios"][0]["attach"]["crawler"] = True
        self.assertFalse(verify_portfolio_delete(POPULATED, after_del, position=1))

        # Surviving metadata mutation (status changed) must fail link create verification.
        fields = portfolio_link_fields(POPULATED, LINK)
        after_add = deepcopy(POPULATED)
        after_add["portfolio"]["formData"]["portfolios"][0]["attach"]["status"] = 9
        after_add["portfolio"]["formData"]["portfolios"].append({
            "name": LINK["name"],
            "attach": {
                "name": LINK["attachName"], "status": 0, "url": LINK["url"],
                "fileId": "", "thumbnailFileId": "", "src": "", "crawler": False,
            },
            "attachType": {"text": "Link", "value": 2},
            "sort": 3,
        })
        self.assertFalse(verify_portfolio_link_create(POPULATED, after_add, fields=fields))

    def test_portfolio_fields_reject_duplicate_proposed_identities(self):
        from test_portfolio_records import POPULATED, FIRST, LINK
        from job_platforms.providers.tw104.portfolio_records import (
            portfolio_file_fields, portfolio_link_fields,
        )

        with self.assertRaises(UnsupportedWrite):
            portfolio_file_fields(
                POPULATED,
                {"name": FIRST["name"], "attachName": FIRST["attach"]["name"]},
            )
        doc_with_link = deepcopy(POPULATED)
        doc_with_link["portfolio"]["formData"]["portfolios"].append({
            "name": LINK["name"],
            "attach": {
                "name": LINK["attachName"], "status": 0, "url": LINK["url"],
                "fileId": "", "thumbnailFileId": "", "src": "", "crawler": False,
            },
            "attachType": {"text": "Link", "value": 2},
            "sort": 3,
        })
        with self.assertRaises(UnsupportedWrite):
            portfolio_link_fields(doc_with_link, LINK)

    def test_skill_verification_detects_theme_change(self):
        from job_platforms.providers.tw104.skill_records import (
            skill_operation_body, verify_skill_operation,
        )

        before = {
            "skill": {
                "formData": {
                    "themeChoose": {"selectedTheme": {"value": 1}},
                    "skills": [{"name": "Python", "desc": "old", "tag": [], "sort": 1}],
                },
            },
        }
        body = skill_operation_body(before, "update", position=1, changes={"desc": "new"})
        after = deepcopy(before)
        after["skill"]["formData"]["skills"][0]["desc"] = "new"
        self.assertTrue(verify_skill_operation(before, after, "update", body=body, position=1))
        after["skill"]["formData"]["themeChoose"]["selectedTheme"]["value"] = 2
        self.assertFalse(verify_skill_operation(before, after, "update", body=body, position=1))

    def test_http_api_sanitizes_validation_errors_on_under18_route(self):
        from httpx import AsyncClient, ASGITransport
        from job_platforms.http_api import create_app
        from job_platforms.providers.tw104.auth import AuthConfig

        token = "x" * 32
        app = create_app(
            AuthConfig("u", "p"), api_token=token, allow_experimental_writes=True,
        )
        secret_doc = "SENSITIVE_UNDER18_DOC_9999"

        async def run():
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test.invalid",
            ) as http:
                return await http.post(
                    "/v1/tw104/resumes/synthetic/under18",
                    headers={"Authorization": f"Bearer {token}"},
                    json=[{"birthdayDocument": secret_doc, "idType": 1}],
                )

        resp = asyncio.run(run())
        self.assertEqual(resp.status_code, 422)
        self.assertNotIn(secret_doc, resp.text)
        self.assertNotIn("input", resp.text)

    def test_http_api_plan_batch_holds_action_lock(self):
        from httpx import AsyncClient, ASGITransport
        from job_platforms.http_api import create_app
        from job_platforms.providers.tw104.auth import AuthConfig

        token = "y" * 32
        app = create_app(AuthConfig("u", "p"), api_token=token)
        lock_held_during_plan = []

        class SpyClient:
            async def plan_batch(self, resume_id, steps, *, expected_timestamp):
                lock_held_during_plan.append(app.state.action_lock.locked())
                return {"resume_id": resume_id, "step_count": len(steps), "persisted": False}

        app.state.client = SpyClient()

        async def run():
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test.invalid",
            ) as http:
                return await http.post(
                    "/v1/tw104/resumes/synthetic/batch/plan",
                    headers={"Authorization": f"Bearer {token}", "If-Match": "100"},
                    json=[{"type": "theme", "section": "skill", "selected_theme": 2}],
                )

        resp = asyncio.run(run())
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(lock_held_during_plan, [True])

    def test_portfolio_sort_resolves_descending_native_sort_ids(self):
        from test_portfolio_records import POPULATED, FIRST, SECOND
        from job_platforms.providers.tw104.record_sort import verify_sort

        third = deepcopy(SECOND)
        third["name"] = "Synthetic Attachment 3"
        third["attach"]["name"] = "third-synthetic.pdf"
        third["sort"] = 3

        # Descending GET order: [C(3), B(2), A(1)]
        before = deepcopy(POPULATED)
        before["portfolio"]["formData"]["portfolios"] = [
            deepcopy(third), deepcopy(SECOND), deepcopy(FIRST),
        ]
        # Moving native sort 1 (A) -> 3 yields ascending [B(1), C(2), A(3)],
        # returned in descending GET order as [A(3), C(2), B(1)].
        after = deepcopy(POPULATED)
        after["portfolio"]["formData"]["portfolios"] = [
            {**deepcopy(FIRST), "sort": 3},
            {**deepcopy(third), "sort": 2},
            {**deepcopy(SECOND), "sort": 1},
        ]
        self.assertTrue(verify_sort(before, after, "portfolio", 1, 3))

    def test_experience_verification_detects_untouched_native_logo_mutation(self):
        from test_experience_records import BASE as EXP_SAMPLE
        from job_platforms.providers.tw104.experience_records import (
            experience_operation_body, verify_experience_operation,
        )

        before = deepcopy(EXP_SAMPLE)
        rows = before["experience"]["formData"]["experiences"]
        second = deepcopy(rows[0])
        second["companyName"] = "Untouched Co"
        second["logo"] = "https://cdn.example.invalid/logo-original.png"
        second["sort"] = 2
        rows.append(second)

        body = experience_operation_body(
            before, "update", position=1, changes={"jobName": "Staff Engineer"},
        )
        after = deepcopy(before)
        after["experience"]["formData"]["experiences"][0]["jobName"] = "Staff Engineer"
        self.assertTrue(
            verify_experience_operation(before, after, "update", body=body, position=1)
        )
        after["experience"]["formData"]["experiences"][1]["logo"] = "https://cdn.example.invalid/mutated.png"
        self.assertFalse(
            verify_experience_operation(before, after, "update", body=body, position=1)
        )

    def test_education_verification_detects_untouched_native_field_mutation(self):
        from test_education_records import BASE as EDU_SAMPLE
        from job_platforms.providers.tw104.education_records import (
            education_operation_body, verify_education_operation,
        )

        before = deepcopy(EDU_SAMPLE)
        rows = before["education"]["formData"]["educations"]
        second = deepcopy(rows[0])
        second["name"] = "Untouched University"
        second["highest"] = {"text": "Bachelors", "value": 7}
        second["sort"] = 2
        rows.append(second)

        body = education_operation_body(
            before, "update", position=1, changes={"name": "Updated University"},
        )
        after = deepcopy(before)
        after["education"]["formData"]["educations"][0]["name"] = "Updated University"
        self.assertTrue(
            verify_education_operation(before, after, "update", body=body, position=1)
        )
        # Mutating display label on untouched sibling must fail native comparison.
        after["education"]["formData"]["educations"][1]["highest"]["text"] = "Drifted Label"
        self.assertFalse(
            verify_education_operation(before, after, "update", body=body, position=1)
        )

    def test_portfolio_theme_change_normalizes_rotating_file_tokens(self):
        from test_portfolio_records import POPULATED
        from job_platforms.providers.tw104.layout_theme import verify_theme_write

        before = deepcopy(POPULATED)
        after = deepcopy(POPULATED)
        after["portfolio"]["formData"]["themeChoose"]["selectedTheme"] = {
            "text": "Grid", "value": 2, "name": "PortfolioThemeGrid",
        }
        # Rotate FILE-only signed tokens on the portfolio item.
        for key in ("fileId", "thumbnailFileId", "src", "url"):
            after["portfolio"]["formData"]["portfolios"][0]["attach"][key] = f"rotated-{key}"
        self.assertTrue(verify_theme_write(before, after, "portfolio", 2))

        # Mutating a LINK URL must still fail.
        after["portfolio"]["formData"]["portfolios"][0]["attachType"]["value"] = 2
        before["portfolio"]["formData"]["portfolios"][0]["attachType"]["value"] = 2
        self.assertFalse(verify_theme_write(before, after, "portfolio", 2))

    def test_browser_transport_classifies_write_evaluate_exception_as_verification_error(self):
        from job_platforms.providers.tw104.transport import BrowserTransport

        class FailingPage:
            url = "https://pda.104.com.tw/profile/edit"
            async def evaluate(self, *args, **kwargs):
                raise RuntimeError("Target closed https://secret.example/?token=leak")

        transport = BrowserTransport(FailingPage())
        transport._profile_version = "ver-1"
        with self.assertRaises(VerificationError) as ctx:
            asyncio.run(transport.put_json("/profile/ajax/resumeByBlock/bio", {"x": 1}))
        self.assertNotIn("leak", str(ctx.exception))

    def test_save_edit_classifies_first_section_readback_failure_as_verification_error(self):
        from job_platforms.core.errors import UpstreamError
        from job_platforms.core.patch import EditPlan, JsonPatchOperation
        from job_platforms.providers.tw104.client import Resume104Client

        class ReadbackFailsTransport:
            async def put_json(self, path, data, *, params=None):
                return {"success": True}

        class Client(Resume104Client):
            def __init__(self):
                super().__init__(transport=ReadbackFailsTransport())
                self.reads = 0
            async def get_resume(self, version):
                self.reads += 1
                if self.reads > 1:
                    raise UpstreamError("/profile/ajax/resumeByBlock", 502)
                return {
                    "resume": {"vno": version},
                    "resumeTimestamp": 100,
                    "bio": {"formData": {"bio": {"chi": "old", "eng": "old"}}},
                }

        plan = EditPlan("synthetic", 100, [
            JsonPatchOperation("replace", "/bio/formData/bio/chi", "new"),
        ])
        with self.assertRaises(VerificationError):
            asyncio.run(Client().save_edit(plan))

    def test_batch_rejects_external_target_section_change_before_adopting_baseline(self):
        from test_skill_records import Client as SkillClient

        client = SkillClient()
        real_get = client.get_resume
        reads = 0

        async def hijack_target_on_post_check(version):
            nonlocal reads
            reads += 1
            doc = await real_get(version)
            # 1=batch initial GET, 2=mutate_skill before, 3=mutate_skill verify GET,
            # 4=batch post-step GET -> external editor mutates the target skill!
            if reads == 4:
                doc["skill"]["formData"]["skills"][0]["desc"] = "external hijack"
                doc["resumeTimestamp"] += 1
            return doc

        client.get_resume = hijack_target_on_post_check
        with self.assertRaises(PartialWriteError) as ctx:
            asyncio.run(client.apply_batch(
                "synthetic",
                [
                    {"type": "record", "section": "skill", "action": "update", "position": 1, "changes": {"desc": "step1"}},
                    {"type": "record", "section": "skill", "action": "update", "position": 1, "changes": {"desc": "step2"}},
                ],
                expected_timestamp=123,
            ))
        self.assertEqual(ctx.exception.verified_sections, ["1:skill.update"])
        self.assertEqual(ctx.exception.failed_section, "1:skill.update:post-check")

    def test_cli_exposes_sanitized_partial_write_progress(self):
        import io
        import json
        from unittest.mock import patch
        from job_platforms import cli

        async def _raise_partial(_args):
            raise PartialWriteError(["bio"], "certificate")

        buf = io.StringIO()
        with patch.object(cli, "_parser") as mock_parser, \
             patch.object(cli, "_run", side_effect=_raise_partial), \
             patch("sys.stderr", buf):
            mock_parser.return_value.parse_args.return_value = object()
            with self.assertRaises(SystemExit) as ctx:
                cli.main()
        self.assertEqual(ctx.exception.code, 1)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["error"], "PartialWriteError")
        self.assertEqual(payload["verified_sections"], ["bio"])
        self.assertEqual(payload["failed_section"], "certificate")
        self.assertIn("inspect before retrying", payload["message"].lower())

    def test_legacy_custom_text_and_layout_allow_expected_sidebar_toggle(self):
        from copy import deepcopy

        class CustomSidebarTransport:
            def __init__(self):
                self.doc = {
                    "resume": {"vno": "synthetic"},
                    "resumeTimestamp": 100,
                    "bio": {"formData": {"bio": {"chi": "keep", "eng": ""}}},
                    "sidebar": [{"id": "bio"}],
                }
                self.corrupt_sidebar = False

            async def get_json(self, path, *, params=None):
                if path == "/profile/ajax/options":
                    return {"data": {"optionsCustomTheme": [
                        {"value": 1, "text": "Classic"},
                        {"value": 2, "text": "Banner"},
                        {"value": 3, "text": "Text"},
                    ]}}
                return {"data": deepcopy(self.doc)}

            async def request(self, method, path, *, params=None, json_data=None):
                payload = json_data["blockValueList"]["custom"]
                raw_sort = payload["custom"]["sort"]
                slot_num = raw_sort[0] if isinstance(raw_sort, list) else raw_sort
                slot_key = f"custom{slot_num}"
                self.doc["resumeTimestamp"] += 1
                if method == "POST":
                    form = deepcopy(payload)
                    theme_val = form["themeChoose"]["selectedTheme"]
                    if isinstance(theme_val, int):
                        form["themeChoose"]["selectedTheme"] = {
                            "value": theme_val,
                            "text": {1: "Classic", 2: "Banner", 3: "Text"}[theme_val],
                        }
                    self.doc[slot_key] = {"formData": form}
                    if self.corrupt_sidebar:
                        self.doc["sidebar"] = [{"id": slot_key}]
                    else:
                        self.doc["sidebar"].append({"id": slot_key})
                elif method == "DELETE":
                    self.doc.pop(slot_key, None)
                    self.doc["sidebar"] = [
                        row for row in self.doc["sidebar"] if row["id"] != slot_key
                    ]
                return {"success": True}

        transport = CustomSidebarTransport()
        client = Resume104Client(transport=transport)

        created_text = asyncio.run(client.mutate_custom_text(
            "synthetic", "create", slot=1, expected_timestamp=100,
            name="Notes", introduction_html="<p>hello</p>",
        ))
        self.assertTrue(created_text["verified"])
        self.assertEqual(transport.doc["sidebar"], [{"id": "bio"}, {"id": "custom1"}])

        deleted_text = asyncio.run(client.mutate_custom_text(
            "synthetic", "delete", slot=1, expected_timestamp=101,
        ))
        self.assertTrue(deleted_text["verified"])
        self.assertEqual(transport.doc["sidebar"], [{"id": "bio"}])

        created_layout = asyncio.run(client.mutate_custom_layout(
            "synthetic", "create", slot=2, expected_timestamp=102,
            theme=1, name="Showcase",
            content={
                "duration": {
                    "startYear": "2024", "startMonth": 1,
                    "endYear": "2024", "endMonth": 6,
                },
                "isInProgress": False,
                "introduction_html": "<p>desc</p>",
                "url": "",
                "media": {"type": 0},
            },
        ))
        self.assertTrue(created_layout["verified"])
        self.assertEqual(transport.doc["sidebar"], [{"id": "bio"}, {"id": "custom2"}])

        deleted_layout = asyncio.run(client.mutate_custom_layout(
            "synthetic", "delete", slot=2, expected_timestamp=103,
        ))
        self.assertTrue(deleted_layout["verified"])
        self.assertEqual(transport.doc["sidebar"], [{"id": "bio"}])

        transport.corrupt_sidebar = True
        with self.assertRaises(VerificationError):
            asyncio.run(client.mutate_custom_text(
                "synthetic", "create", slot=3, expected_timestamp=104,
                name="Bad", introduction_html="<p>bad</p>",
            ))

    def test_project_sort_normalizes_rotating_media_tokens_but_keeps_links_strict(self):
        from copy import deepcopy
        from job_platforms.providers.tw104.record_sort import verify_sort

        def _proj_row(sort, name, img):
            return {
                "sort": sort,
                "name": name,
                "duration": {"startYear": "2024", "startMonth": "1", "endYear": "2024", "endMonth": "6"},
                "isInProgress": False,
                "introduction": "<p>desc</p>",
                "url": "",
                "img": img,
            }

        theme = {"selectedTheme": {"value": 1, "text": "Classic"}}
        before = {
            "project": {"formData": {
                "themeChoose": theme,
                "projects": [
                    _proj_row(1, "Image Project", {
                        "type": 1, "fileId": "$$:v1:img-tok-1",
                        "url": "/profile/images/old-img",
                        "thumbnailUrl": "https://cdn.example/old-thumb.png",
                        "fileName": "cover.png",
                    }),
                    _proj_row(2, "Video Project", {
                        "type": 2, "fileId": "$$:v1:vid-tok-1",
                        "url": "https://ori.doc.104.com.tw/old-signed-vid.mp4",
                        "thumbnailUrl": "https://cdn.example/old-vthumb.png",
                        "fileName": "demo.mp4",
                    }),
                ],
            }},
        }
        after = deepcopy(before)
        after["project"]["formData"]["projects"] = [
            _proj_row(1, "Video Project", {
                "type": 2, "fileId": "$$:v1:vid-tok-ROTATED",
                "url": "https://ori.doc.104.com.tw/new-signed-vid.mp4",
                "thumbnailUrl": "https://cdn.example/new-vthumb.png",
                "fileName": "demo.mp4",
            }),
            _proj_row(2, "Image Project", {
                "type": 1, "fileId": "$$:v1:img-tok-ROTATED",
                "url": "/profile/images/new-img",
                "thumbnailUrl": "https://cdn.example/new-thumb.png",
                "fileName": "cover.png",
            }),
        ]
        self.assertTrue(verify_sort(before, after, "project", 1, 2))

        link_before = {
            "project": {"formData": {
                "themeChoose": theme,
                "projects": [
                    _proj_row(1, "Link A", {"type": 3, "url": "https://youtu.be/aaa"}),
                    _proj_row(2, "Link B", {"type": 3, "url": "https://youtu.be/bbb"}),
                ],
            }},
        }
        link_after = {
            "project": {"formData": {
                "themeChoose": theme,
                "projects": [
                    _proj_row(1, "Link B", {"type": 3, "url": "https://youtu.be/TAMPERED"}),
                    _proj_row(2, "Link A", {"type": 3, "url": "https://youtu.be/aaa"}),
                ],
            }},
        }
        self.assertFalse(verify_sort(link_before, link_after, "project", 1, 2))

    def test_batch_allows_validated_project_sidebar_toggle_and_blocks_damage(self):
        from copy import deepcopy

        class ProjectBatchTransport:
            def __init__(self):
                self.doc = {
                    "resume": {"vno": "synthetic"},
                    "resumeTimestamp": 200,
                    "bio": {"formData": {"bio": {"chi": "keep", "eng": ""}}},
                    "project": {"formData": {}},
                    "sidebar": [{"id": "bio"}],
                }

            async def get_json(self, path, *, params=None):
                if path == "/profile/ajax/options":
                    return {"data": {"optionsProjectTheme": [
                        {"value": 1, "text": "Classic"},
                    ]}}
                return {"data": deepcopy(self.doc)}

            async def request(self, method, path, *, params=None, json_data=None):
                self.doc["resumeTimestamp"] += 1
                if method == "POST":
                    rec = deepcopy(json_data["blockValueList"]["project"]["projects"][0])
                    rec.pop("file", None)
                    rec["sort"] = 1
                    rec["img"] = {"type": 0}
                    self.doc["project"]["formData"] = {
                        "projects": [rec],
                        "themeChoose": {"selectedTheme": {"value": 1, "text": "Classic"}},
                    }
                    if not any(r.get("id") == "project" for r in self.doc["sidebar"]):
                        self.doc["sidebar"].append({"id": "project"})
                elif method == "DELETE":
                    self.doc["project"]["formData"] = {}
                    self.doc["sidebar"] = [
                        r for r in self.doc["sidebar"] if r.get("id") != "project"
                    ]
                return {"success": True}

        transport = ProjectBatchTransport()
        client = Resume104Client(transport=transport)
        result = asyncio.run(client.apply_batch(
            "synthetic",
            [
                {
                    "type": "record", "section": "project", "action": "create",
                    "changes": {
                        "name": "First Project",
                        "introduction": "<p>Built something</p>",
                        "duration": {
                            "startYear": "2024", "startMonth": "1",
                            "endYear": "2024", "endMonth": "6",
                        },
                        "isInProgress": False,
                        "url": "",
                    },
                },
                {
                    "type": "record", "section": "project", "action": "delete",
                    "position": 1,
                },
            ],
            expected_timestamp=200,
        ))
        self.assertTrue(result["verified"])
        self.assertEqual(result["verified_steps"], ["1:project.create", "2:project.delete"])
        self.assertEqual(transport.doc["sidebar"], [{"id": "bio"}])

    def test_project_sort_resolves_descending_native_sort_ids(self):
        from job_platforms.providers.tw104.record_sort import verify_sort

        def _row(sort, name):
            return {
                "sort": sort, "name": name,
                "duration": {"startYear": "2024", "startMonth": "1", "endYear": "2024", "endMonth": "6"},
                "isInProgress": False, "introduction": "<p>x</p>", "url": "",
                "img": {"type": 0},
            }

        theme = {"selectedTheme": {"value": 1, "text": "Classic"}}
        before = {"project": {"formData": {
            "themeChoose": theme,
            "projects": [_row(3, "C"), _row(2, "B"), _row(1, "A")],
        }}}
        # Native 1<->2 swap swaps A(1) and B(2), leaving C(3) in place.
        after_correct = {"project": {"formData": {
            "themeChoose": theme,
            "projects": [_row(3, "C"), _row(2, "A"), _row(1, "B")],
        }}}
        after_wrong = {"project": {"formData": {
            "themeChoose": theme,
            "projects": [_row(3, "B"), _row(2, "C"), _row(1, "A")],
        }}}
        self.assertTrue(verify_sort(before, after_correct, "project", 1, 2))
        self.assertFalse(verify_sort(before, after_wrong, "project", 1, 2))

    def test_theme_verification_normalizes_rotating_project_media_tokens(self):
        from copy import deepcopy
        from job_platforms.providers.tw104.layout_theme import verify_theme_write

        before = {
            "skill": {"formData": {
                "skills": [{"sort": 1, "name": "Python", "desc": "ok"}],
                "themeChoose": {"selectedTheme": {"value": 1, "text": "T1"}},
            }},
            "project": {"formData": {
                "themeChoose": {"selectedTheme": {"value": 1, "text": "P1"}},
                "projects": [
                    {
                        "sort": 1, "name": "Img", "introduction": "<p>a</p>",
                        "duration": {"startYear": "2024", "startMonth": "1", "endYear": "2024", "endMonth": "6"},
                        "isInProgress": False, "url": "",
                        "img": {
                            "type": 1, "fileId": "$$:v1:old-tok",
                            "url": "/profile/images/old", "thumbnailUrl": "https://cdn.example/old.png",
                        },
                    },
                    {
                        "sort": 2, "name": "Link", "introduction": "<p>b</p>",
                        "duration": {"startYear": "2024", "startMonth": "1", "endYear": "2024", "endMonth": "6"},
                        "isInProgress": False, "url": "",
                        "img": {"type": 3, "url": "https://youtu.be/keep"},
                    },
                ],
            }},
        }
        after_skill = deepcopy(before)
        after_skill["skill"]["formData"]["themeChoose"]["selectedTheme"] = {"value": 2, "text": "T2"}
        after_skill["project"]["formData"]["projects"][0]["img"].update({
            "fileId": "$$:v1:new-tok", "url": "/profile/images/new",
            "thumbnailUrl": "https://cdn.example/new.png",
        })
        self.assertTrue(verify_theme_write(before, after_skill, "skill", 2))

        after_project = deepcopy(before)
        after_project["project"]["formData"]["themeChoose"]["selectedTheme"] = {"value": 2, "text": "P2"}
        after_project["project"]["formData"]["projects"][0]["img"].update({
            "fileId": "$$:v1:new-tok-2", "url": "/profile/images/new2",
            "thumbnailUrl": "https://cdn.example/new2.png",
        })
        self.assertTrue(verify_theme_write(before, after_project, "project", 2))

        after_tampered_link = deepcopy(after_skill)
        after_tampered_link["project"]["formData"]["projects"][1]["img"]["url"] = "https://youtu.be/tampered"
        self.assertFalse(verify_theme_write(before, after_tampered_link, "skill", 2))

    def test_legacy_custom_verifiers_normalize_image_bearing_siblings(self):
        from copy import deepcopy
        from job_platforms.providers.tw104.custom_text_contract import (
            custom_text_update_body, verify_custom_text_mutation,
        )
        from job_platforms.providers.tw104.custom_layout_records import (
            layout_operation_body, verify_layout_mutation,
        )

        sibling_img = {
            "formData": {
                "themeChoose": {"selectedTheme": {"value": 4, "text": "Image"}},
                "custom": {
                    "sort": 2, "name": "Gallery",
                    "content": [{
                        "file": [{
                            "type": 1, "fileId": "$$:v1:old-custom-tok",
                            "url": "/profile/images/old-custom",
                        }],
                    }],
                },
            }
        }
        text_before = {
            "custom1": {"formData": {
                "themeChoose": {"selectedTheme": {"value": 3, "text": "Text"}},
                "custom": {
                    "sort": 1, "name": "Old",
                    "content": [{
                        "introduction": "<p>old</p>", "url": "", "isInProgress": False,
                        "duration": {"startYear": "", "startMonth": "", "endYear": "", "endMonth": ""},
                        "file": [{"type": 0, "fileId": "", "url": ""}],
                    }],
                },
            }},
            "custom2": deepcopy(sibling_img),
        }
        text_body = custom_text_update_body(text_before["custom1"]["formData"], name="New")
        text_after = deepcopy(text_before)
        text_after["custom1"]["formData"]["custom"]["name"] = "New"
        text_after["custom2"]["formData"]["custom"]["content"][0]["file"][0].update({
            "fileId": "$$:v1:rotated-custom-tok", "url": "/profile/images/rotated-custom",
        })
        self.assertTrue(verify_custom_text_mutation(
            text_before, text_after, "update", slot=1, body=text_body,
        ))
        text_tampered = deepcopy(text_after)
        text_tampered["custom2"]["formData"]["custom"]["name"] = "Tampered"
        self.assertFalse(verify_custom_text_mutation(
            text_before, text_tampered, "update", slot=1, body=text_body,
        ))

        layout_before = {
            "custom1": {"formData": {
                "themeChoose": {"selectedTheme": {"value": 1, "text": "Classic"}},
                "custom": {
                    "sort": 1, "name": "Old",
                    "content": [{
                        "introduction": "<p>old</p>", "url": "", "isInProgress": False,
                        "duration": {"startYear": "2024", "startMonth": 1, "endYear": "2024", "endMonth": 6},
                        "file": [{"type": 0, "fileId": "", "url": ""}],
                    }],
                },
            }},
            "custom2": deepcopy(sibling_img),
        }
        layout_body = layout_operation_body(layout_before, "update", slot=1, name="New")
        layout_after = deepcopy(layout_before)
        layout_after["custom1"]["formData"]["custom"]["name"] = "New"
        layout_after["custom2"]["formData"]["custom"]["content"][0]["file"][0].update({
            "fileId": "$$:v1:rotated-custom-tok-2", "url": "/profile/images/rotated-custom-2",
        })
        self.assertTrue(verify_layout_mutation(
            layout_before, layout_after, "update", slot=1, body=layout_body,
        ))

    def test_project_video_upload_rechecks_revision_before_final_write(self):
        from copy import deepcopy
        from job_platforms.core.errors import ConflictError

        class ConcurrentVideoClient(Resume104Client):
            def __init__(self):
                self.doc = {
                    "resume": {"vno": "synthetic"},
                    "resumeTimestamp": 300,
                    "project": {"formData": {
                        "themeChoose": {"selectedTheme": {"value": 1, "text": "Classic"}},
                        "projects": [{
                            "sort": 1, "name": "Original Name",
                            "duration": {"startYear": "2024", "startMonth": "1", "endYear": "2024", "endMonth": "6"},
                            "isInProgress": False, "introduction": "<p>desc</p>", "url": "",
                            "img": {"type": 0},
                        }],
                    }},
                }
                self.put_calls = 0

                class DummyTransport:
                    def __init__(self, owner):
                        self.owner = owner
                    async def request(self, method, path, *, params=None, json_data=None):
                        self.owner.put_calls += 1
                        return {"success": True}

                super().__init__(transport=DummyTransport(self))

            async def get_resume(self, version):
                return deepcopy(self.doc)

            async def _upload_project_video(self, version, video):
                # Simulate external edit while S3 upload is in flight.
                self.doc["resumeTimestamp"] = 301
                self.doc["project"]["formData"]["projects"][0]["name"] = "External Edit"
                return ("$$:v1:uploaded-vid", "mp4")

        client = ConcurrentVideoClient()
        with self.assertRaises(ConflictError):
            asyncio.run(client.mutate_project(
                "synthetic", "update", position=1, expected_timestamp=300,
                changes={"media": {
                    "type": "video", "filename": "demo.mp4", "ext": "mp4",
                    "content_base64": "AAAAHGZ0eXBpc29tAAACAGlzb21pc28y",
                }},
            ))
        self.assertEqual(client.put_calls, 0)

    def test_batch_preserves_nested_patch_partial_write_progress(self):
        from job_platforms.core.patch import EditPlan
        from test_skill_records import Client as SkillClient

        client = SkillClient()

        async def _plan_edit(version, operations):
            current = await client.get_resume(version)
            return EditPlan(version, current["resumeTimestamp"], []), {}

        async def _save_edit(plan):
            raise PartialWriteError(["bio"], "certificate")

        client.plan_edit = _plan_edit
        client.save_edit = _save_edit
        with self.assertRaises(PartialWriteError) as ctx:
            asyncio.run(client.apply_batch(
                "synthetic",
                [
                    {"type": "record", "section": "skill", "action": "update", "position": 1, "changes": {"desc": "step1"}},
                    {"type": "patch", "operations": [
                        {"op": "replace", "path": "/bio/formData/bio/chi", "value": "x"},
                    ]},
                ],
                expected_timestamp=123,
            ))
        self.assertEqual(ctx.exception.verified_sections, ["1:skill.update", "2:patch:bio"])
        self.assertEqual(ctx.exception.failed_section, "2:patch:certificate")

    def test_certificate_block_allows_valid_sidebar_transition_and_rejects_collateral_sidebar_change(self):
        from job_platforms.providers.tw104.client import Resume104Client

        class CertSidebarClient(Resume104Client):
            def __init__(self, doc, *, corrupt_sidebar: bool = False):
                self.doc = deepcopy(doc)
                self.corrupt_sidebar = corrupt_sidebar

                class DummyTransport:
                    def __init__(self, owner):
                        self.owner = owner

                    async def request(self, method, path, *, params=None, json_data=None):
                        if method == "PUT":
                            others = json_data["blockValueList"]["certificate"]["others"]
                            self.owner.doc["certificate"] = {
                                "formData": {
                                    "certificate": {
                                        "certifications": [],
                                        "others": others,
                                    }
                                }
                            }
                            if self.owner.corrupt_sidebar:
                                self.owner.doc["sidebar"] = [{"id": "certificate"}]
                            else:
                                self.owner.doc["sidebar"] = [
                                    *self.owner.doc["sidebar"],
                                    {"id": "certificate"},
                                ]
                        elif method == "DELETE":
                            self.owner.doc["certificate"] = {"formData": {}}
                            self.owner.doc["sidebar"] = [
                                r for r in self.owner.doc["sidebar"]
                                if r.get("id") != "certificate"
                            ]
                        self.owner.doc["resumeTimestamp"] += 1
                        return {"success": True}

                super().__init__(transport=DummyTransport(self))

            async def get_resume(self, version):
                return deepcopy(self.doc)

        base_doc = {
            "resumeTimestamp": 10,
            "sidebar": [{"id": "bio"}],
            "bio": {"formData": {"bio": {"chi": "ok"}}},
            "certificate": {"formData": {}},
        }
        client = CertSidebarClient(base_doc)
        init_res = asyncio.run(client.mutate_certificate_block(
            "synthetic", "initialize", expected_timestamp=10, others="AWS SAA",
        ))
        self.assertTrue(init_res["verified"])
        self.assertEqual(client.doc["sidebar"], [{"id": "bio"}, {"id": "certificate"}])

        clear_res = asyncio.run(client.mutate_certificate_block(
            "synthetic", "clear", expected_timestamp=11,
        ))
        self.assertTrue(clear_res["verified"])
        self.assertEqual(client.doc["sidebar"], [{"id": "bio"}])

        corrupt_client = CertSidebarClient(base_doc, corrupt_sidebar=True)
        with self.assertRaises(VerificationError):
            asyncio.run(corrupt_client.mutate_certificate_block(
                "synthetic", "initialize", expected_timestamp=10, others="AWS SAA",
            ))

    def test_legacy_layout_parser_accepts_native_month_selector_and_progress_list(self):
        from job_platforms.providers.tw104.custom_layout_records import (
            layout_form, layout_operation_body, verify_layout_mutation,
        )

        before = {"resumeTimestamp": 100}
        content = {
            "duration": {
                "startYear": "2025", "startMonth": 2,
                "endYear": "", "endMonth": 0,
            },
            "isInProgress": True,
            "introduction_html": "<p>Demo</p>",
            "url": "",
            "media": {"type": 0},
        }
        body = layout_operation_body(
            before, "create", slot=1, theme=1, name="Classic Slot",
            content=content,
            options={"optionsCustomTheme": [{"value": 1}]},
        )
        after = {
            "resumeTimestamp": 101,
            "custom1": {
                "formData": {
                    "custom": {
                        "name": "Classic Slot",
                        "sort": 1,
                        "content": [{
                            "duration": {
                                "startYear": "2025",
                                "startMonth": {"text": 2, "value": 2},
                                "endYear": "",
                                "endMonth": {},
                                "index": -1,
                                "durationGroup": {},
                            },
                            "isInProgress": ["1"],
                            "introduction": "<p>Demo</p>",
                            "url": "",
                            "file": [{"type": 0, "url": "", "fileId": ""}],
                        }],
                    },
                    "themeChoose": {"selectedTheme": {"value": 1}},
                }
            },
        }
        parsed = layout_form(after, slot=1)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["content"]["duration"]["startMonth"], 2)
        self.assertEqual(parsed["content"]["duration"]["endMonth"], 0)
        self.assertTrue(parsed["content"]["isInProgress"])
        self.assertTrue(verify_layout_mutation(before, after, "create", slot=1, body=body))

        update_body = layout_operation_body(after, "update", slot=1, name="Renamed")
        self.assertEqual(update_body["blockValueList"]["custom"]["custom"]["name"], "Renamed")
        delete_body = layout_operation_body(after, "delete", slot=1)
        self.assertEqual(delete_body["blockValueList"]["custom"]["custom"]["sort"], [1])

    def test_project_metadata_only_update_verifies_retained_media_metadata(self):
        from job_platforms.providers.tw104.project_records import (
            project_operation_body, verify_project_operation,
        )

        before = {
            "resumeTimestamp": 200,
            "project": {
                "formData": {
                    "themeChoose": {"selectedTheme": {"value": 1}},
                    "projects": [{
                        "sort": 1,
                        "name": "Alpha",
                        "duration": {
                            "startYear": "2024", "startMonth": 1,
                            "endYear": "", "endMonth": "",
                        },
                        "isInProgress": True,
                        "introduction": "desc",
                        "url": "",
                        "img": {
                            "type": 1,
                            "fileId": "$$:v1:old-tok",
                            "url": "/profile/images/old.png",
                            "thumbnailStatus": 1,
                            "thumbnailUrl": "https://cdn.example/old.png",
                        },
                    }],
                }
            },
        }
        body = project_operation_body(
            before, "update", position=1, changes={"name": "Alpha v2"},
        )

        # Rotating signed tokens with preserved stable metadata should pass.
        after_rotated = deepcopy(before)
        after_rotated["resumeTimestamp"] = 201
        row_rot = after_rotated["project"]["formData"]["projects"][0]
        row_rot["name"] = "Alpha v2"
        row_rot["img"]["fileId"] = "$$:v1:new-tok"
        row_rot["img"]["url"] = "/profile/images/new.png"
        row_rot["img"]["thumbnailUrl"] = "https://cdn.example/new.png"
        self.assertTrue(verify_project_operation(
            before, after_rotated, "update", body=body, position=1,
        ))

        # Clearing thumbnailStatus during a metadata-only update must fail.
        after_cleared_thumb = deepcopy(after_rotated)
        after_cleared_thumb["project"]["formData"]["projects"][0]["img"]["thumbnailStatus"] = ""
        self.assertFalse(verify_project_operation(
            before, after_cleared_thumb, "update", body=body, position=1,
        ))

        # Changing a nonrotating fileId during a metadata-only update must fail.
        before_nonrot = deepcopy(before)
        before_nonrot["project"]["formData"]["projects"][0]["img"]["fileId"] = "stable-id-1"
        body_nonrot = project_operation_body(
            before_nonrot, "update", position=1, changes={"name": "Alpha v2"},
        )
        after_nonrot_changed = deepcopy(before_nonrot)
        after_nonrot_changed["resumeTimestamp"] = 201
        after_nonrot_changed["project"]["formData"]["projects"][0]["name"] = "Alpha v2"
        after_nonrot_changed["project"]["formData"]["projects"][0]["img"]["fileId"] = "stable-id-2"
        self.assertFalse(verify_project_operation(
            before_nonrot, after_nonrot_changed, "update", body=body_nonrot, position=1,
        ))


if __name__ == "__main__":
    unittest.main()
