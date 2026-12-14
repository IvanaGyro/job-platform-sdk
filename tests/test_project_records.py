"""104 PROJECT no-media native CRUD and sorting, synthetic only."""
import asyncio
from copy import deepcopy
import unittest

from job_platforms.core.errors import ConflictError, UnsupportedWrite, VerificationError
from job_platforms.providers.tw104.client import Resume104Client
from job_platforms.providers.tw104.project_records import (
    project_records, project_operation_body, verify_project_operation,
)
from job_platforms.providers.tw104.record_sort import sort_body, verify_sort

OPTIONS = {"optionsProjectTheme": [
    {"text": "One column", "value": 1}, {"text": "Two", "value": 2},
]}
CHANGES = {
    "name": "Synthetic Project", "duration": {
        "startYear": "2023", "startMonth": 1,
        "endYear": "2024", "endMonth": 12,
    }, "isInProgress": False,
    "introduction": "<p>Test only</p>",
    "url": "https://example.invalid/project",
}
EMPTY = {
    "resume": {"vno": "synthetic"}, "resumeTimestamp": 100,
    "project": {"formData": {}},
}
ROW = {**deepcopy(CHANGES), "img": {"type": 0}, "sort": 1, "isInProgress": 0}
SECOND = {
    **deepcopy(ROW), "name": "Second Synthetic", "sort": 2,
    "url": "https://example.invalid/second",
}
POPULATED = {
    "resume": {"vno": "synthetic"}, "resumeTimestamp": 100,
    "project": {"formData": {
        "projects": [deepcopy(ROW), deepcopy(SECOND)],
        "themeChoose": {"selectedTheme": {
            "text": "One column", "value": 1, "name": "ProjectTheme1Column"
        }},
    }},
}


class FakeTransport:
    def __init__(self, owner, *, ambiguous=False):
        self.owner = owner
        self.calls = []
        self.ambiguous = ambiguous

    async def get_json(self, path):
        assert path == "/profile/ajax/options"
        return {"data": deepcopy(OPTIONS)}

    async def request(self, method, path, *, params, json_data):
        assert path == "/profile/ajax/resumeByBlock/project"
        assert params == {"vno": "synthetic"}
        self.calls.append((method, deepcopy(json_data)))
        data = json_data["blockValueList"]["project"]
        form = self.owner.doc["project"]["formData"]
        if method == "POST":
            if not form:
                form["projects"] = []
                form["themeChoose"] = {"selectedTheme": {
                    "text": "One column", "value": 1, "name": "ProjectTheme1Column"
                }}
            new = data["projects"][0]
            form["projects"].append({
                **{k: deepcopy(new[k]) for k in CHANGES},
                "img": {"type": 0}, "sort": len(form["projects"]) + 1,
            })
        elif method == "PUT":
            record = data["projects"][0]
            for i, old in enumerate(form["projects"]):
                if old["sort"] == record["sort"]:
                    form["projects"][i] = {
                        **{k: deepcopy(record[k]) for k in CHANGES},
                        "img": {"type": 0}, "sort": record["sort"],
                    }
                    break
            else:
                raise AssertionError("Record not found")
        elif method == "DELETE":
            position = data["projects"]["sort"][0]
            form["projects"] = [
                x for x in form["projects"] if x["sort"] != position
            ]
            for i, record in enumerate(form["projects"], 1):
                record["sort"] = i
            if not form["projects"]:
                self.owner.doc["project"]["formData"] = {}
        else:
            raise AssertionError(method)
        self.owner.doc["resumeTimestamp"] += 1
        if self.ambiguous:
            raise VerificationError("Simulated timeout after commit")
        return {"data": {}}

    async def put_json(self, path, body, *, params):
        assert path == "/profile/ajax/swapRecordBySort/project"
        self.calls.append(("SORT", deepcopy(body)))
        move = body["blockValueList"]["project"]["projects"]["sort"]
        rows = self.owner.doc["project"]["formData"]["projects"]
        a,b=move["from"]-1,move["to"]-1
        rows[a],rows[b]=rows[b],rows[a]
        for i,row in enumerate(rows,1):row["sort"]=i
        self.owner.doc["resumeTimestamp"]+=1
        return {"data": {}}


class Client(Resume104Client):
    def __init__(self, doc=EMPTY, *, ambiguous=False):
        self.doc = deepcopy(doc)
        self.transport = FakeTransport(self, ambiguous=ambiguous)
        self._write_lock = asyncio.Lock()

    async def get_resume(self, version):
        assert version == "synthetic"
        return deepcopy(self.doc)


class ProjectTests(unittest.IsolatedAsyncioTestCase):
    def test_empty_first_create_contract(self):
        self.assertEqual(project_records(EMPTY), [])
        body = project_operation_body(EMPTY, "create", changes=CHANGES, options=OPTIONS)
        self.assertEqual(body, {"blockValueList": {"project": {
            "projects": [{
                **deepcopy(CHANGES), "isInProgress": 0,
                "file": {"type": 0, "content": ""},
            }],
            "themeChoose": {"selectedTheme": 1},
        }}})
        self.assertNotIn("sort", body["blockValueList"]["project"]["projects"][0])
        self.assertNotIn("img", body["blockValueList"]["project"]["projects"][0])

    def test_update_existing_no_media_and_delete_sort(self):
        update = project_operation_body(
            POPULATED, "update", changes={"name": "Updated Synthetic"},
            position=2,
        )
        wire = update["blockValueList"]["project"]["projects"][0]
        self.assertEqual(wire["sort"], 2)
        self.assertEqual(wire["name"], "Updated Synthetic")
        self.assertEqual(
            project_operation_body(POPULATED, "delete", position=1),
            {"blockValueList": {"project": {"projects": {"sort": [1]}}}},
        )
        self.assertEqual(
            sort_body(POPULATED, "project", 1, 2),
            {"blockValueList": {"project": {
                "projects": {"sort": {"from": 1, "to": 2}}
            }}},
        )

    def test_reject_media_uploads_and_bad_forms(self):
        for bad in (
            {"name": "Too Few"},
            {**CHANGES, "name": "a" * 121},
            {**CHANGES, "introduction": "x" * 4001},
            {**CHANGES, "url": "javascript:alert(1)"},
            {**CHANGES, "url": "https://example.invalid/" + "a" * 200},
            {**CHANGES, "isInProgress": [1, 2]},
            {**CHANGES, "img": {"type": 1}},
            {**CHANGES, "duration": {"startYear": "2024"}},
        ):
            with self.subTest(keys=list(bad)), self.assertRaises(UnsupportedWrite):
                project_operation_body(EMPTY, "create", changes=bad, options=OPTIONS)
        media = deepcopy(POPULATED)
        media["project"]["formData"]["projects"][0]["img"]["type"] = 1
        with self.assertRaises(UnsupportedWrite):
            project_operation_body(
                media, "update", changes={"name": "No media overwrite"},
                position=1,
            )
        with self.assertRaises(UnsupportedWrite):
            project_operation_body(EMPTY, "create", changes=CHANGES)
        with self.assertRaises(UnsupportedWrite):
            project_operation_body(POPULATED, "delete", position=3)
        with self.assertRaises(UnsupportedWrite):
            project_operation_body(POPULATED, "update", position=1, changes={"file": "evil"})

    async def test_create_update_clear_empty_block(self):
        client = Client()
        added = await client.mutate_project(
            "synthetic", "create", changes=CHANGES, expected_timestamp=100,
        )
        self.assertTrue(added["verified"])
        self.assertEqual(added["position"], 1)
        changed = await client.mutate_project(
            "synthetic", "update", position=1,
            changes={"name": "Updated Synthetic"}, expected_timestamp=101,
        )
        self.assertTrue(changed["verified"])
        removed = await client.mutate_project(
            "synthetic", "delete", position=1, expected_timestamp=102,
        )
        self.assertTrue(removed["verified"])
        self.assertEqual(client.doc["project"]["formData"], {})
        self.assertEqual(
            [entry[0] for entry in client.transport.calls], ["POST", "PUT", "DELETE"]
        )

    async def test_stale_or_ambiguous_write_never_retried(self):
        client=Client(doc=POPULATED)
        with self.assertRaises(ConflictError):
            await client.mutate_project(
                "synthetic", "delete", position=1, expected_timestamp=99
            )
        self.assertFalse(client.transport.calls)
        client=Client(doc=POPULATED, ambiguous=True)
        with self.assertRaises(VerificationError):
            await client.mutate_project(
                "synthetic", "update", position=1,
                changes={"name": "New"}, expected_timestamp=100,
            )
        self.assertEqual(len(client.transport.calls), 1)

    async def test_project_sort_one_swap(self):
        client=Client(doc=POPULATED)
        before=await client.get_resume("synthetic")
        result=await client.sort_records(
            "synthetic","project",1,2,expected_timestamp=100,
        )
        self.assertTrue(result["verified"])
        self.assertTrue(verify_sort(
            before, client.doc, "project", 1, 2,
        ))
        self.assertEqual(client.transport.calls[0][0], "SORT")

    def test_verification_rejects_sibling_changes(self):
        doc=deepcopy(POPULATED)
        body=project_operation_body(doc, "delete", position=1)
        after=deepcopy(doc)
        after["project"]["formData"]["projects"]=[{**deepcopy(SECOND),"sort":1}]
        self.assertTrue(verify_project_operation(
            doc, after, "delete", body=body, position=1
        ))
        after["project"]["formData"]["projects"][0]["name"]="unexpected"
        self.assertFalse(verify_project_operation(
            doc, after, "delete", body=body, position=1
        ))


SAMPLE_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+X2dIAAAAASUVORK5CYII="
)


class ProjectMediaTests(unittest.TestCase):
    def test_create_image_and_preserve_on_text_update(self):
        create_changes = {
            **deepcopy(CHANGES),
            "media": {
                "type": "image",
                "content_base64": SAMPLE_PNG_B64,
                "ext": "PNG",
            },
        }
        body = project_operation_body(
            EMPTY, "create", changes=create_changes, options=OPTIONS,
        )
        file_obj = body["blockValueList"]["project"]["projects"][0]["file"]
        self.assertEqual(file_obj, {"type": 1, "content": SAMPLE_PNG_B64, "ext": "png"})

        after_create = deepcopy(EMPTY)
        after_create["resumeTimestamp"] = 101
        after_create["project"]["formData"] = {
            "themeChoose": {"selectedTheme": {"text": "One", "value": 1, "name": "ProjectTheme1Column"}},
            "projects": [{
                **deepcopy(CHANGES),
                "isInProgress": [],
                "img": {
                    "type": 1,
                    "fileId": "$$:v1:tokenA",
                    "url": "/profile/images/tokenA.png",
                    "thumbnailStatus": "",
                    "thumbnailUrl": "",
                },
                "sort": 1,
            }],
        }
        self.assertTrue(verify_project_operation(
            EMPTY, after_create, "create", body=body, position=None,
        ))

        update_body = project_operation_body(
            after_create, "update", position=1, changes={"name": "Renamed With Image"},
        )
        self.assertEqual(
            update_body["blockValueList"]["project"]["projects"][0]["file"],
            {"type": 1, "content": "", "ext": ""},
        )
        after_update = deepcopy(after_create)
        after_update["resumeTimestamp"] = 102
        after_update["project"]["formData"]["projects"][0]["name"] = "Renamed With Image"
        after_update["project"]["formData"]["projects"][0]["img"]["fileId"] = "$$:v1:tokenB"
        after_update["project"]["formData"]["projects"][0]["img"]["url"] = "/profile/images/tokenB.png"
        self.assertTrue(verify_project_operation(
            after_create, after_update, "update", body=update_body, position=1,
        ))

    def test_video_link_preserve_and_clear_to_none(self):
        yt_url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        link_body = project_operation_body(
            POPULATED, "update", position=1,
            changes={"media": {"type": "link", "url": yt_url}},
        )
        self.assertEqual(
            link_body["blockValueList"]["project"]["projects"][0]["file"],
            {"type": 3, "content": yt_url, "ext": ""},
        )
        after_link = deepcopy(POPULATED)
        after_link["resumeTimestamp"] = 101
        after_link["project"]["formData"]["projects"][0]["img"] = {
            "type": 3,
            "fileId": "",
            "url": yt_url,
            "thumbnailStatus": "",
            "thumbnailUrl": "",
        }
        self.assertTrue(verify_project_operation(
            POPULATED, after_link, "update", body=link_body, position=1,
        ))

        # Text-only update preserves existing video link.
        keep_body = project_operation_body(
            after_link, "update", position=1, changes={"name": "Video Link Kept"},
        )
        self.assertEqual(
            keep_body["blockValueList"]["project"]["projects"][0]["file"],
            {"type": 3, "content": yt_url, "ext": ""},
        )

        # Clear media back to NONE (type=0).
        clear_body = project_operation_body(
            after_link, "update", position=1, changes={"media": {"type": "none"}},
        )
        self.assertEqual(
            clear_body["blockValueList"]["project"]["projects"][0]["file"],
            {"type": 0, "content": "", "ext": ""},
        )
        after_clear = deepcopy(POPULATED)
        after_clear["resumeTimestamp"] = 102
        self.assertTrue(verify_project_operation(
            after_link, after_clear, "update", body=clear_body, position=1,
        ))

    def test_video_s3_upload_preserve_and_verify(self):
        import asyncio, base64, struct
        from job_platforms.providers.tw104.client import Resume104Client
        from job_platforms.providers.tw104.project_records import extract_project_video_upload
        from job_platforms.providers.tw104.transport import BrowserResponse

        def make_mp4():
            ftyp = struct.pack(">I4s", 20, b"ftyp") + b"isom\x00\x00\x02\x00isom"
            return base64.b64encode(ftyp + b"\x00" * 16).decode("ascii")

        mp4_b64 = make_mp4()
        video_media = {
            "type": "video",
            "filename": "demo.mp4",
            "ext": "mp4",
            "content_base64": mp4_b64,
        }
        extracted = extract_project_video_upload({"media": video_media})
        self.assertEqual(extracted["filename"], "demo.mp4")
        self.assertEqual(extracted["content_type"], "video/mp4")
        self.assertEqual(extracted["ext"], "mp4")

        # Without uploaded_video signature result, project_operation_body refuses.
        with self.assertRaises(UnsupportedWrite):
            project_operation_body(
                EMPTY, "create",
                changes={**deepcopy(CHANGES), "media": video_media},
                options=OPTIONS,
            )

        body = project_operation_body(
            EMPTY, "create",
            changes={**deepcopy(CHANGES), "media": video_media},
            options=OPTIONS,
            uploaded_video=("sig_file_id_123", "mp4"),
        )
        self.assertEqual(
            body["blockValueList"]["project"]["projects"][0]["file"],
            {"type": 2, "content": "sig_file_id_123", "ext": "mp4"},
        )

        after_create = deepcopy(EMPTY)
        after_create["resumeTimestamp"] = 101
        after_create["project"]["formData"] = {
            "themeChoose": {"selectedTheme": {"text": "One", "value": 1, "name": "ProjectTheme1Column"}},
            "projects": [{
                **deepcopy(CHANGES),
                "isInProgress": [],
                "img": {
                    "type": 2,
                    "fileId": "$$:v1:vidA",
                    "url": "",
                    "thumbnailStatus": 1,
                    "thumbnailUrl": "",
                },
                "sort": 1,
            }],
        }
        self.assertTrue(verify_project_operation(
            EMPTY, after_create, "create", body=body, position=None,
        ))

        # Text-only update preserves S3 video with {type:2, content:"", ext:""}.
        upd_body = project_operation_body(
            after_create, "update", position=1, changes={"name": "Renamed Video"},
        )
        self.assertEqual(
            upd_body["blockValueList"]["project"]["projects"][0]["file"],
            {"type": 2, "content": "", "ext": ""},
        )
        after_upd = deepcopy(after_create)
        after_upd["resumeTimestamp"] = 102
        after_upd["project"]["formData"]["projects"][0]["name"] = "Renamed Video"
        self.assertTrue(verify_project_operation(
            after_create, after_upd, "update", body=upd_body, position=1,
        ))

        # Client integration: uploadSignature -> upload_to_ori_doc -> POST project.
        class FakeVideoTransport:
            def __init__(self):
                self.doc = {
                    **deepcopy(EMPTY),
                    "vno": "abc12345",
                    "resumeTimestamp": 1760000100,
                    "sidebar": {"formData": {"sidebar": []}},
                }
                self.s3_calls = []
                self.req_calls = []

            async def get_json(self, path, *, params=None):
                if path == "/profile/ajax/options":
                    return {"data": deepcopy(OPTIONS)}
                return {"data": {
                    **deepcopy(self.doc),
                    "resume": {"vno": "abc12345"},
                }}

            async def upload_to_ori_doc(self, *, fields, filename, content_type, content):
                self.s3_calls.append((fields["key"], filename, content_type, len(content)))
                return BrowserResponse(status=204, content_type="", data=None)

            async def request(self, method, path, *, params=None, json_data=None, **kw):
                self.req_calls.append((method, path))
                if path == "/profile/ajax/uploadSignature":
                    return BrowserResponse(status=200, content_type="application/json", data={
                        "data": {
                            "uploadDomain": "ori.doc.104.com.tw",
                            "objectKey": "video/key.mp4",
                            "fileId": "fid_s3_999",
                            "acl": "private",
                            "xAmzCredential": "cred",
                            "xAmzAlgorithm": "AWS4-HMAC-SHA256",
                            "xAmzDate": "20261215T000000Z",
                            "policyDocument": "pol",
                            "signature": "sig",
                        }
                    })
                if method == "POST" and path == "/profile/ajax/resumeByBlock/project":
                    self.doc = {
                        **deepcopy(after_create),
                        "vno": "abc12345",
                        "resumeTimestamp": 1760000101,
                        "sidebar": {"formData": {"sidebar": []}},
                    }
                    return BrowserResponse(status=200, content_type="application/json", data={"data": {}})
                raise AssertionError(f"Unexpected {method} {path}")

        tx = FakeVideoTransport()
        client = Resume104Client(None, transport=tx)
        res = asyncio.run(client.mutate_project(
            "abc12345", "create",
            expected_timestamp=1760000100,
            changes={**deepcopy(CHANGES), "media": video_media},
        ))
        self.assertTrue(res["verified"])
        self.assertEqual(len(tx.s3_calls), 1)
        self.assertEqual(tx.s3_calls[0][0], "video/key.mp4")

    def test_rejects_invalid_media_payloads(self):
        invalid_media = [
            {"type": "video", "content_base64": "abc"},
            {"type": "video", "filename": "bad.avi", "ext": "avi", "content_base64": SAMPLE_PNG_B64},
            {"type": "video", "filename": "mismatch.mov", "ext": "mp4", "content_base64": SAMPLE_PNG_B64},
            {"type": "video", "filename": "notmp4.mp4", "ext": "mp4", "content_base64": SAMPLE_PNG_B64},
            {"type": "image", "content_base64": f"data:image/png;base64,{SAMPLE_PNG_B64}", "ext": "png"},
            {"type": "image", "content_base64": "not-valid-base64!!!", "ext": "png"},
            {"type": "image", "content_base64": SAMPLE_PNG_B64, "ext": "gif"},
            {"type": "link", "url": "ftp://example.com/not-http"},
            {"type": "none", "extra": 1},
            "not-a-dict",
        ]
        for media in invalid_media:
            with self.subTest(media=media), self.assertRaises(UnsupportedWrite):
                project_operation_body(
                    POPULATED, "update", position=1, changes={"media": media},
                )


if __name__=="__main__":
    unittest.main()
