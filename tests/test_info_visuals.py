"""Tests for 104 P0-05 (INFO backgroundColor) and P0-06a (INFO personalCover)."""
import asyncio
import base64
from copy import deepcopy
import unittest

from job_platforms.core.errors import ConflictError, UnsupportedWrite, VerificationError
from job_platforms.providers.tw104.client import Resume104Client
from job_platforms.providers.tw104.info_cover import (
    COVER_TYPE_IMAGE,
    COVER_TYPE_LINK,
    COVER_TYPE_NONE,
    COVER_TYPE_VIDEO,
    cover_image_body,
    cover_link_body,
    cover_video_body,
    cover_video_upload_spec,
)
from job_platforms.providers.tw104.layout_theme import (
    normalize_info_background_color,
    theme_body,
)
from job_platforms.providers.tw104.transport import BrowserResponse


OPTIONS = {
    "optionsInfoTheme": [
        {"value": i, "text": f"Theme {i}"} for i in range(1, 11)
    ],
    "optionsSkillTheme": [{"value": 1, "text": "List"}, {"value": 2, "text": "Card"}],
}


def make_doc():
    return {
        "resume": {"vno": "synthetic"},
        "resumeTimestamp": 100,
        "info": {
            "formData": {
                "info": {
                    "motto": "Original motto",
                    "personalCover": {
                        "type": 0,
                        "url": "",
                        "fileId": "",
                        "thumbnailUrl": "",
                        "thumbnailStatus": 0,
                    },
                },
                "addOn": {"englishName": "Synth"},
                "themeChoose": {
                    "selectedTheme": {"value": 1, "text": "Classic", "name": "InfoThemeClassic"},
                    "backgroundColor": "",
                },
                "summaryDisplay": [],
            }
        },
        "skill": {
            "formData": {
                "themeChoose": {"selectedTheme": {"value": 1, "text": "List"}},
                "skills": [],
            }
        },
    }


class FakeVisualsTransport:
    def __init__(self, owner, *, corrupt_other=False, on_s3_upload=None, stale_image_readback=False):
        self.owner = owner
        self.corrupt_other = corrupt_other
        self.on_s3_upload = on_s3_upload
        self.stale_image_readback = stale_image_readback
        self.calls = []
        self.s3_uploads = []

    async def get_json(self, path, *, params=None):
        assert path == "/profile/ajax/options"
        return {"data": deepcopy(OPTIONS)}

    async def put_json(self, path, data, *, params=None):
        assert path == "/profile/ajax/resumeByBlock/layout"
        assert params == {"vno": "synthetic"}
        self.calls.append(("PUT", path, deepcopy(data)))
        tc = data["blockValueList"]["layout"]["themeChoose"]
        if tc["block"] == "info":
            self.owner.doc["info"]["formData"]["themeChoose"]["selectedTheme"] = {
                "value": tc["selectedTheme"],
                "text": f"Theme {tc['selectedTheme']}",
                "name": f"Theme{tc['selectedTheme']}",
            }
            self.owner.doc["info"]["formData"]["themeChoose"]["backgroundColor"] = tc.get(
                "backgroundColor", ""
            )
            if self.corrupt_other:
                self.owner.doc["info"]["formData"]["info"]["motto"] = "Corrupted"
            self.owner.doc["resumeTimestamp"] += 1
        return {"data": {}}

    async def upload_to_ori_doc(self, *, fields, filename, content_type, content):
        self.s3_uploads.append({
            "fields": deepcopy(fields),
            "filename": filename,
            "content_type": content_type,
            "size": len(content),
        })
        if self.on_s3_upload is not None:
            self.on_s3_upload(self.owner.doc)
        return BrowserResponse(status=204, content_type="", data=None)

    async def request(self, method, path, *, params=None, json_data=None):
        self.calls.append((method, path, deepcopy(params), deepcopy(json_data)))
        if path == "/profile/ajax/uploadSignature":
            return BrowserResponse(
                status=200,
                content_type="application/json",
                data={
                    "data": {
                        "uploadDomain": "ori.doc.104.com.tw",
                        "objectKey": "video/key.mp4",
                        "fileId": "vid-file-123",
                        "acl": "private",
                        "xAmzCredential": "cred",
                        "xAmzAlgorithm": "AWS4-HMAC-SHA256",
                        "xAmzDate": "20261218T000000Z",
                        "policyDocument": "policy",
                        "signature": "sig",
                    }
                },
            )
        assert path == "/profile/ajax/upload/coverImage"
        assert params == {"vno": "synthetic"}
        if method == "DELETE":
            self.owner.doc["info"]["formData"]["info"]["personalCover"] = {
                "type": 0,
                "url": "",
                "fileId": "background",
                "thumbnailUrl": "",
                "thumbnailStatus": "",
            }
        elif method == "POST":
            ctype = json_data["type"]
            if ctype == COVER_TYPE_IMAGE:
                if self.stale_image_readback:
                    return BrowserResponse(
                        status=200, content_type="application/json", data={"data": "Upload Success"},
                    )
                self.owner.doc["info"]["formData"]["info"]["personalCover"] = {
                    "type": COVER_TYPE_IMAGE,
                    "url": "https://cdn.example.invalid/cover.png",
                    "fileId": "",
                    "thumbnailUrl": "",
                    "thumbnailStatus": 0,
                }
            elif ctype == COVER_TYPE_LINK:
                self.owner.doc["info"]["formData"]["info"]["personalCover"] = {
                    "type": COVER_TYPE_LINK,
                    "url": json_data["content"],
                    "fileId": "",
                    "thumbnailUrl": "",
                    "thumbnailStatus": 0,
                }
            elif ctype == COVER_TYPE_VIDEO:
                self.owner.doc["info"]["formData"]["info"]["personalCover"] = {
                    "type": COVER_TYPE_VIDEO,
                    "url": "",
                    "fileId": json_data["content"],
                    "thumbnailUrl": "",
                    "thumbnailStatus": 1,
                }
        if self.corrupt_other:
            self.owner.doc["info"]["formData"]["info"]["motto"] = "Corrupted"
        self.owner.doc["resumeTimestamp"] += 1
        return BrowserResponse(
            status=200, content_type="application/json", data={"data": "Upload Success"},
        )


class FakeVisualsClient(Resume104Client):
    def __init__(self, *, corrupt_other=False, on_s3_upload=None, stale_image_readback=False):
        self.doc = make_doc()
        self.transport = FakeVisualsTransport(
            self,
            corrupt_other=corrupt_other,
            on_s3_upload=on_s3_upload,
            stale_image_readback=stale_image_readback,
        )
        self._write_lock = asyncio.Lock()
        self._verified_snapshots = {}

    async def get_resume(self, resume_id):
        assert str(resume_id) == "synthetic"
        return deepcopy(self.doc)


class InfoVisualsTests(unittest.IsolatedAsyncioTestCase):
    def test_background_color_validation_and_theme_body(self):
        self.assertEqual(normalize_info_background_color(4, "#EDDFCD"), "#eddfcd")
        self.assertEqual(normalize_info_background_color(1, ""), "")
        with self.assertRaises(UnsupportedWrite):
            normalize_info_background_color(1, "#ffffff")
        with self.assertRaises(UnsupportedWrite):
            normalize_info_background_color(4, "")
        with self.assertRaises(UnsupportedWrite):
            normalize_info_background_color(4, "#fff")
        with self.assertRaises(UnsupportedWrite):
            normalize_info_background_color(4, "red")

        doc = make_doc()
        body = theme_body(doc, OPTIONS, "info", 4, background_color="#EDDFCD")
        self.assertEqual(
            body,
            {"blockValueList": {"layout": {"themeChoose": {
                "block": "info", "selectedTheme": 4, "backgroundColor": "#eddfcd",
            }}}},
        )
        plain = theme_body(doc, OPTIONS, "info", 1, background_color="")
        self.assertEqual(
            plain,
            {"blockValueList": {"layout": {"themeChoose": {
                "block": "info", "selectedTheme": 1, "backgroundColor": "",
            }}}},
        )
        with self.assertRaises(UnsupportedWrite):
            theme_body(doc, OPTIONS, "skill", 2, background_color="#ffffff")

    async def test_set_theme_background_color_lifecycle(self):
        client = FakeVisualsClient()
        res1 = await client.set_theme(
            "synthetic", "info", 4, expected_timestamp=100, background_color="#EDDFCD",
        )
        self.assertTrue(res1["persisted"])
        self.assertEqual(res1["background_color"], "#eddfcd")

        # Changing color on same theme must NOT short-circuit as no-op.
        res2 = await client.set_theme(
            "synthetic", "info", 4, expected_timestamp=101, background_color="#ecedcd",
        )
        self.assertTrue(res2["persisted"])
        self.assertEqual(res2["background_color"], "#ecedcd")

        # Same theme + same color IS a no-op.
        res3 = await client.set_theme(
            "synthetic", "info", 4, expected_timestamp=102, background_color="#ECEDCD",
        )
        self.assertFalse(res3["persisted"])
        self.assertEqual(res3["background_color"], "#ecedcd")

        # Restore back to non-colored Classic theme 1.
        res4 = await client.set_theme(
            "synthetic", "info", 1, expected_timestamp=102, background_color="",
        )
        self.assertTrue(res4["persisted"])
        self.assertEqual(res4["background_color"], "")

        with self.assertRaises(ConflictError):
            await client.set_theme(
                "synthetic", "info", 4, expected_timestamp=99, background_color="#eddfcd",
            )

        bad_client = FakeVisualsClient(corrupt_other=True)
        with self.assertRaises(VerificationError):
            await bad_client.set_theme(
                "synthetic", "info", 4, expected_timestamp=100, background_color="#eddfcd",
            )

    def test_cover_payload_validators(self):
        img = cover_image_body(b"\x89PNG\r\n\x1a\n", ext=".PNG")
        self.assertEqual(img["type"], COVER_TYPE_IMAGE)
        self.assertEqual(img["ext"], "png")
        self.assertEqual(base64.b64decode(img["content"]), b"\x89PNG\r\n\x1a\n")
        with self.assertRaises(UnsupportedWrite):
            cover_image_body(b"", ext="png")
        with self.assertRaises(UnsupportedWrite):
            cover_image_body(b"abc", ext="webp")

        link = cover_link_body("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        self.assertEqual(link, {
            "type": COVER_TYPE_LINK,
            "content": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "ext": "",
        })
        with self.assertRaises(UnsupportedWrite):
            cover_link_body("ftp://example.invalid/video")

        spec = cover_video_upload_spec(
            video_bytes=b"fake-video", filename="clip.mov", content_type="video/quicktime",
        )
        self.assertEqual(spec["ext"], "mov")
        vbody = cover_video_body("vid-1", ext="quicktime")
        self.assertEqual(vbody, {"type": COVER_TYPE_VIDEO, "content": "vid-1", "ext": "mov"})
        with self.assertRaises(UnsupportedWrite):
            cover_video_upload_spec(
                video_bytes=b"x", filename="clip.avi", content_type="video/x-msvideo",
            )

    async def test_mutate_info_cover_lifecycle(self):
        client = FakeVisualsClient()
        # Delete when already empty -> no-op
        noop_del = await client.mutate_info_cover("synthetic", "delete", expected_timestamp=100)
        self.assertFalse(noop_del["persisted"])

        # Upload image
        res_img = await client.mutate_info_cover(
            "synthetic", "set_image", expected_timestamp=100,
            image_bytes=b"\x89PNG\r\n\x1a\n", image_ext="png",
        )
        self.assertTrue(res_img["persisted"])
        self.assertEqual(res_img["cover_type"], COVER_TYPE_IMAGE)

        # Set link
        res_link = await client.mutate_info_cover(
            "synthetic", "set_link", expected_timestamp=101,
            link_url="https://youtu.be/example123",
        )
        self.assertTrue(res_link["persisted"])
        self.assertEqual(res_link["cover_type"], COVER_TYPE_LINK)

        # Same link -> no-op
        noop_link = await client.mutate_info_cover(
            "synthetic", "set_link", expected_timestamp=102,
            link_url="https://youtu.be/example123",
        )
        self.assertFalse(noop_link["persisted"])

        # Set video (S3 + coverImage)
        res_vid = await client.mutate_info_cover(
            "synthetic", "set_video", expected_timestamp=102,
            video_bytes=b"\x00\x00\x00\x18ftypmp42",
            video_filename="demo.mp4",
            video_content_type="video/mp4",
        )
        self.assertTrue(res_vid["persisted"])
        self.assertEqual(res_vid["cover_type"], COVER_TYPE_VIDEO)
        self.assertEqual(len(client.transport.s3_uploads), 1)

        # Delete cover -> restores to type=0
        res_del = await client.mutate_info_cover("synthetic", "delete", expected_timestamp=103)
        self.assertTrue(res_del["persisted"])
        self.assertEqual(res_del["cover_type"], COVER_TYPE_NONE)

        # Conflict check
        with self.assertRaises(ConflictError):
            await client.mutate_info_cover("synthetic", "delete", expected_timestamp=99)

        # Fail-closed verification on unrelated corruption
        bad_client = FakeVisualsClient(corrupt_other=True)
        with self.assertRaises(VerificationError):
            await bad_client.mutate_info_cover(
                "synthetic", "set_link", expected_timestamp=100,
                link_url="https://youtu.be/example123",
            )

    async def test_set_video_rejects_concurrent_edit_during_s3_upload(self):
        # Case 1: concurrent revision bump during S3 upload
        def bump_revision(doc):
            doc["resumeTimestamp"] += 1

        client1 = FakeVisualsClient(on_s3_upload=bump_revision)
        with self.assertRaises(ConflictError):
            await client1.mutate_info_cover(
                "synthetic", "set_video", expected_timestamp=100,
                video_bytes=b"\x00\x00\x00\x18ftypmp42",
                video_filename="demo.mp4",
                video_content_type="video/mp4",
            )
        self.assertEqual(len(client1.transport.s3_uploads), 1)
        self.assertFalse(
            any(path == "/profile/ajax/upload/coverImage" for _, path, _, _ in client1.transport.calls)
        )

        # Case 2: concurrent INFO/cover edit even if timestamp did not change
        def mutate_cover_same_ts(doc):
            doc["info"]["formData"]["info"]["personalCover"] = {
                "type": COVER_TYPE_LINK,
                "url": "https://youtu.be/other",
                "fileId": "",
                "thumbnailUrl": "",
                "thumbnailStatus": 0,
            }

        client2 = FakeVisualsClient(on_s3_upload=mutate_cover_same_ts)
        with self.assertRaises(ConflictError):
            await client2.mutate_info_cover(
                "synthetic", "set_video", expected_timestamp=100,
                video_bytes=b"\x00\x00\x00\x18ftypmp42",
                video_filename="demo.mp4",
                video_content_type="video/mp4",
            )
        self.assertFalse(
            any(path == "/profile/ajax/upload/coverImage" for _, path, _, _ in client2.transport.calls)
        )

    async def test_set_image_replacement_verification_and_stale_readback(self):
        # First-time image upload from type=0 is verified=True
        client = FakeVisualsClient()
        res1 = await client.mutate_info_cover(
            "synthetic", "set_image", expected_timestamp=100,
            image_bytes=b"\x89PNG\r\n\x1a\n", image_ext="png",
        )
        self.assertTrue(res1["persisted"])
        self.assertTrue(res1["verified"])
        self.assertNotIn("media_content_verified", res1)

        # Replacing existing type=1 image with updated revision reports
        # verified=False + metadata_verified=True + media_content_verified=False
        res2 = await client.mutate_info_cover(
            "synthetic", "set_image", expected_timestamp=101,
            image_bytes=b"\x89PNG\r\n\x1a\nnew", image_ext="png",
        )
        self.assertTrue(res2["persisted"])
        self.assertFalse(res2["verified"])
        self.assertTrue(res2["metadata_verified"])
        self.assertFalse(res2["media_content_verified"])

        # Replacing existing type=1 image with unchanged read-back fails closed
        stale_client = FakeVisualsClient(stale_image_readback=True)
        stale_client.doc["info"]["formData"]["info"]["personalCover"] = {
            "type": COVER_TYPE_IMAGE,
            "url": "https://cdn.example.invalid/old.png",
            "fileId": "",
            "thumbnailUrl": "",
            "thumbnailStatus": 0,
        }
        with self.assertRaises(VerificationError):
            await stale_client.mutate_info_cover(
                "synthetic", "set_image", expected_timestamp=100,
                image_bytes=b"\x89PNG\r\n\x1a\nnew", image_ext="png",
            )


if __name__ == "__main__":
    unittest.main()
