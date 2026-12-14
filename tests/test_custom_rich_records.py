"""Unit tests for 104 CUSTOM IMAGE=4 and MAGAZINE=5 guarded CRUD (P0-10)."""
from copy import deepcopy
import unittest

from job_platforms.core.errors import UnsupportedWrite
from job_platforms.providers.tw104.custom_rich_records import (
    rich_form, rich_operation_body, verify_rich_mutation,
)
from job_platforms.providers.tw104.patch_verification import (
    verify_optional_block_sidebar_transition,
)

PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
YT_URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
OPTIONS = {
    "optionsCustomTheme": [
        {"value": 1, "name": "CustomThemeClassic"},
        {"value": 2, "name": "CustomThemeBanner"},
        {"value": 3, "name": "CustomThemeText"},
        {"value": 4, "name": "CustomThemeImage"},
        {"value": 5, "name": "CustomThemeMagazine"},
    ]
}
BASE_DOC = {
    "resume": {"vno": "synthetic"},
    "resumeTimestamp": 100,
    "sidebar": [{"id": "info"}, {"id": "bio"}],
}


class CustomRichRecordsTests(unittest.TestCase):
    def test_image_create_preserve_second_slot_and_delete(self):
        body = rich_operation_body(
            BASE_DOC, "create", slot=1, theme=4, name="ImgTitle",
            contents=[{"media": {"type": "image", "content_base64": PNG_B64, "ext": "png"}}],
            options=OPTIONS,
        )
        self.assertEqual(
            body["blockValueList"]["custom"]["custom"]["content"],
            [{"file": [{"type": 1, "content": PNG_B64, "ext": "png"}]}],
        )
        after_create = deepcopy(BASE_DOC)
        after_create["resumeTimestamp"] = 101
        after_create["sidebar"].append({"id": "custom1"})
        after_create["custom1"] = {
            "formData": {
                "custom": {
                    "name": "ImgTitle",
                    "sort": 1,
                    "content": [{
                        "duration": {"startYear": "", "startMonth": {}, "endYear": "", "endMonth": {}},
                        "isInProgress": [],
                        "introduction": "",
                        "url": "",
                        "file": [
                            {
                                "type": 1,
                                "fileId": "$$:v1:tokA",
                                "url": "/profile/images/$$:v1:tokA?vno=synthetic",
                                "thumbnailStatus": "",
                                "thumbnailUrl": "",
                            },
                            {
                                "type": 0,
                                "fileId": "",
                                "url": "",
                                "thumbnailStatus": "",
                                "thumbnailUrl": "",
                            },
                        ],
                    }],
                },
                "themeChoose": {
                    "selectedTheme": {"text": "純圖片", "value": 4, "name": "CustomThemeImage"}
                },
            }
        }
        self.assertTrue(verify_rich_mutation(BASE_DOC, after_create, "create", slot=1, body=body))
        self.assertTrue(verify_optional_block_sidebar_transition(BASE_DOC, after_create, "custom1"))

        upd_body = rich_operation_body(
            after_create, "update", slot=1, name="ImgTitle2",
            contents=[
                {"media": {"type": "keep"}},
                {"media": {"type": "image", "content_base64": PNG_B64, "ext": "png"}},
            ],
        )
        self.assertEqual(
            upd_body["blockValueList"]["custom"]["custom"]["content"],
            [{"file": [
                {"type": 1, "content": "", "ext": ""},
                {"type": 1, "content": PNG_B64, "ext": "png"},
            ]}],
        )
        after_upd = deepcopy(after_create)
        after_upd["custom1"]["formData"]["custom"]["name"] = "ImgTitle2"
        after_upd["custom1"]["formData"]["custom"]["content"][0]["file"][1] = {
            "type": 1,
            "fileId": "$$:v1:tokB",
            "url": "/profile/images/$$:v1:tokB?vno=synthetic",
            "thumbnailStatus": "",
            "thumbnailUrl": "",
        }
        self.assertTrue(verify_rich_mutation(after_create, after_upd, "update", slot=1, body=upd_body))

        del_body = rich_operation_body(after_upd, "delete", slot=1)
        self.assertEqual(del_body, {"blockValueList": {"custom": {"custom": {"sort": [1]}}}})
        self.assertTrue(verify_rich_mutation(after_upd, BASE_DOC, "delete", slot=1, body=del_body))
        self.assertTrue(verify_optional_block_sidebar_transition(after_upd, BASE_DOC, "custom1"))

    def test_magazine_create_preserve_clear_and_delete(self):
        mag_contents = [
            {
                "duration": {"startYear": "2023", "startMonth": 1, "endYear": "2024", "endMonth": 6},
                "isInProgress": False,
                "introduction_html": "First",
                "url": "https://example.com/1",
                "media": {"type": "image", "content_base64": PNG_B64, "ext": "png"},
            },
            {
                "duration": {"startYear": "2024", "startMonth": 7, "endYear": "", "endMonth": 0},
                "isInProgress": True,
                "introduction_html": "Second",
                "url": "https://example.com/2",
                "media": {"type": "link", "url": YT_URL},
            },
        ]
        body = rich_operation_body(
            BASE_DOC, "create", slot=1, theme=5, name="MagTitle",
            contents=mag_contents, options=OPTIONS,
        )
        after_create = deepcopy(BASE_DOC)
        after_create["sidebar"].append({"id": "custom1"})
        after_create["custom1"] = {
            "formData": {
                "custom": {
                    "name": "MagTitle",
                    "sort": 1,
                    "content": [
                        {
                            "duration": {
                                "startYear": "2023",
                                "startMonth": {"text": 1, "value": 1},
                                "endYear": "2024",
                                "endMonth": {"text": 6, "value": 6},
                            },
                            "isInProgress": [],
                            "introduction": "First",
                            "url": "https://example.com/1",
                            "file": [{
                                "type": 1,
                                "fileId": "$$:v1:mag1",
                                "url": "/profile/images/$$:v1:mag1?vno=synthetic",
                                "thumbnailStatus": "",
                                "thumbnailUrl": "",
                            }],
                        },
                        {
                            "duration": {
                                "startYear": "2024",
                                "startMonth": {"text": 7, "value": 7},
                                "endYear": "",
                                "endMonth": {},
                            },
                            "isInProgress": ["1"],
                            "introduction": "Second",
                            "url": "https://example.com/2",
                            "file": [{
                                "type": 3,
                                "fileId": "",
                                "url": YT_URL,
                                "thumbnailStatus": "",
                                "thumbnailUrl": "",
                            }],
                        },
                    ],
                },
                "themeChoose": {
                    "selectedTheme": {"text": "雜誌風格", "value": 5, "name": "CustomThemeMagazine"}
                },
            }
        }
        self.assertIsNotNone(rich_form(after_create, slot=1))
        self.assertTrue(verify_rich_mutation(BASE_DOC, after_create, "create", slot=1, body=body))

        # Omitted media on item 0 preserves image; explicit none clears item 1.
        upd_body = rich_operation_body(
            after_create, "update", slot=1, name="MagTitle2",
            contents=[
                {"introduction_html": "First updated"},
                {"introduction_html": "Second updated", "url": "", "media": {"type": "none"}},
            ],
        )
        rows = upd_body["blockValueList"]["custom"]["custom"]["content"]
        self.assertEqual(rows[0]["file"], [{"type": 1, "content": "", "ext": ""}])
        self.assertEqual(rows[1]["file"], [{"type": 0, "content": "", "ext": ""}])

    def test_rejects_invalid_theme_counts_and_media(self):
        with self.assertRaises(UnsupportedWrite):
            rich_operation_body(
                BASE_DOC, "create", slot=1, theme=4, name="BadLink",
                contents=[{"media": {"type": "link", "url": YT_URL}}],
                options=OPTIONS,
            )
        with self.assertRaises(UnsupportedWrite):
            rich_operation_body(
                BASE_DOC, "create", slot=1, theme=4, name="NoImage",
                contents=[{"media": {"type": "none"}}],
                options=OPTIONS,
            )
        with self.assertRaises(UnsupportedWrite):
            rich_operation_body(
                BASE_DOC, "create", slot=1, theme=5, name="OneMagItem",
                contents=[{
                    "duration": {"startYear": "2024", "startMonth": 1, "endYear": "", "endMonth": 0},
                    "isInProgress": True,
                    "introduction_html": "Only one",
                    "url": "",
                    "media": {"type": "none"},
                }],
                options=OPTIONS,
            )

    def test_classic_banner_media_and_cross_theme_conversion(self):
        c_body = rich_operation_body(
            BASE_DOC, "create", slot=1, theme=1, name="ClassicImg",
            contents=[{
                "duration": {"startYear": "2023", "startMonth": 2, "endYear": "2024", "endMonth": 5},
                "isInProgress": False,
                "introduction_html": "Classic intro",
                "url": "https://example.com/c",
                "media": {"type": "image", "content_base64": PNG_B64, "ext": "png"},
            }],
            options=OPTIONS,
        )
        after_c = deepcopy(BASE_DOC)
        after_c["sidebar"].append({"id": "custom1"})
        after_c["custom1"] = {
            "formData": {
                "custom": {
                    "name": "ClassicImg",
                    "sort": 1,
                    "content": [{
                        "duration": {
                            "startYear": "2023", "startMonth": {"text": 2, "value": 2},
                            "endYear": "2024", "endMonth": {"text": 5, "value": 5},
                        },
                        "isInProgress": [],
                        "introduction": "Classic intro",
                        "url": "https://example.com/c",
                        "file": [{
                            "type": 1,
                            "fileId": "$$:v1:c1",
                            "url": "/profile/images/$$:v1:c1?vno=synthetic",
                            "thumbnailStatus": "",
                            "thumbnailUrl": "",
                        }],
                    }],
                },
                "themeChoose": {
                    "selectedTheme": {"text": "經典風格", "value": 1, "name": "CustomThemeClassic"}
                },
            }
        }
        self.assertTrue(verify_rich_mutation(BASE_DOC, after_c, "create", slot=1, body=c_body))

        # Omitted media preserves existing CLASSIC image.
        keep_body = rich_operation_body(
            after_c, "update", slot=1, contents=[{"introduction_html": "Kept"}],
        )
        self.assertEqual(
            keep_body["blockValueList"]["custom"]["custom"]["content"][0]["file"],
            [{"type": 1, "content": "", "ext": ""}],
        )

        # Cross-theme conversion without explicit contents is rejected.
        with self.assertRaises(UnsupportedWrite):
            rich_operation_body(after_c, "update", slot=1, theme=2, options=OPTIONS)

        # Cross-theme conversion CLASSIC=1 -> BANNER=2 with video link succeeds.
        conv_body = rich_operation_body(
            after_c, "update", slot=1, theme=2, name="BannerLink",
            contents=[{
                "duration": {"startYear": "2024", "startMonth": 1, "endYear": "", "endMonth": 0},
                "isInProgress": True,
                "introduction_html": "Banner intro",
                "url": "https://example.com/b",
                "media": {"type": "link", "url": YT_URL},
            }],
            options=OPTIONS,
        )
        self.assertEqual(conv_body["blockValueList"]["custom"]["themeChoose"]["selectedTheme"], 2)
        self.assertEqual(
            conv_body["blockValueList"]["custom"]["custom"]["content"][0]["file"],
            [{"type": 3, "content": YT_URL, "ext": ""}],
        )


if __name__ == "__main__":
    unittest.main()
