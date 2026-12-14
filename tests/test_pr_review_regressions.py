"""Regression tests for PR #1 review findings."""
from __future__ import annotations

import asyncio
import unittest
from copy import deepcopy

from job_platforms.core.errors import PartialWriteError, UnsupportedWrite, UpstreamError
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


if __name__ == "__main__":
    unittest.main()
