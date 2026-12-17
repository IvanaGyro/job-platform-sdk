"""Unit and regression tests for 104 P1-01 ~ P1-07 and Section 3 live fixes."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

import pytest

from job_platforms.core.errors import (
    ConflictError,
    PartialWriteError,
    ResumeNotFound,
    UnsupportedWrite,
    VerificationError,
)
from job_platforms.providers.tw104.client import Resume104Client
from job_platforms.providers.tw104.language_records import language_type_change_plan
from job_platforms.providers.tw104.project_records import _month, project_operation_body
from job_platforms.providers.tw104.record_sort import (
    INSERTION_SORT_SECTIONS,
    sort_body,
    verify_sort,
)
from job_platforms.providers.tw104.resume_lifecycle import (
    duplicate_resume_body,
    rename_resume_body,
    validate_resume_name,
    verify_resume_deleted,
    verify_resume_duplicated,
    verify_resume_renamed,
)


@dataclass
class _FakeResponse:
    status: int
    data: Any
    content_type: str = "application/json"


# ---------------------------------------------------------------------------
# P1-01: LANGUAGE type change (non-destructive CREATE -> DELETE)
# ---------------------------------------------------------------------------

def _lang_doc(foreign: list[dict] | None = None, local: list[dict] | None = None) -> dict:
    return {
        "resume": {"vno": "123"},
        "resumeTimestamp": 1001,
        "sidebar": [{"id": "language"}],
        "language": {
            "formData": {
                "languages": {
                    "foreign": foreign if foreign is not None else [
                        {
                            "type": {"value": 1, "text": "英文"},
                            "listening": {"value": 3, "text": "精通"},
                            "speaking": {"value": 3, "text": "精通"},
                            "reading": {"value": 3, "text": "精通"},
                            "writing": {"value": 3, "text": "精通"},
                            "certificate": [],
                            "sort": 1,
                        },
                    ],
                    "local": local if local is not None else [],
                },
                "themeChoose": {"selectedTheme": {"value": 1, "text": "經典"}},
            }
        },
    }


class _FakeLangTransport:
    def __init__(self, doc: dict, *, fail_delete: bool = False):
        self.doc = deepcopy(doc)
        self.fail_delete = fail_delete
        self.calls: list[tuple[str, str, dict | None]] = []

    async def get_json(self, path: str, *, params: dict | None = None) -> dict:
        if path == "/profile/ajax/resumeByBlock":
            return {"data": deepcopy(self.doc)}
        if path == "/profile/ajax/inputField":
            return {"data": {"language": {"foreign": {"count": 2}, "local": {"count": 2}}}}
        if path == "/profile/ajax/options":
            return {
                "data": {
                    "optionsForeignType": [
                        {"value": 1, "text": "英文"},
                        {"value": 2, "text": "日文"},
                        {"value": 3, "text": "韓文"},
                    ],
                    "optionsLanguageForeignLevel": [
                        {"value": 3, "text": "精通"},
                    ],
                    "optionsLocalType": [],
                    "optionsLanguageLocalLevel": [],
                }
            }
        raise AssertionError(f"Unexpected GET {path}")

    async def request(self, method: str, path: str, *, params: dict | None = None, json_data: dict | None = None) -> _FakeResponse:
        self.calls.append((method, path, deepcopy(json_data)))
        assert path == "/profile/ajax/resumeByBlock/language"
        if method == "POST":
            added = deepcopy(json_data["blockValueList"]["language"]["languages"]["foreign"][0])
            new_row = {
                "type": {"value": added["type"], "text": f"lang-{added['type']}"},
                "listening": {"value": added["listening"], "text": "精通"},
                "speaking": {"value": added["speaking"], "text": "精通"},
                "reading": {"value": added["reading"], "text": "精通"},
                "writing": {"value": added["writing"], "text": "精通"},
                "certificate": [],
                "sort": len(self.doc["language"]["formData"]["languages"]["foreign"]) + 1,
            }
            self.doc["language"]["formData"]["languages"]["foreign"].append(new_row)
            self.doc["resumeTimestamp"] += 1
            return _FakeResponse(200, {"data": {"status": "SUCCESS"}})
        if method == "DELETE":
            if self.fail_delete:
                raise RuntimeError("simulated delete failure")
            pos = json_data["blockValueList"]["language"]["languages"]["foreign"]["sort"][0]
            rows = self.doc["language"]["formData"]["languages"]["foreign"]
            del rows[pos - 1]
            for i, row in enumerate(rows, start=1):
                row["sort"] = i
            self.doc["resumeTimestamp"] += 1
            return _FakeResponse(200, {"data": {"status": "SUCCESS"}})
        raise AssertionError(f"Unexpected {method} {path}")


def test_p1_01_language_type_change_plan_guards():
    doc = _lang_doc()
    # Same type returns None (normal PUT update)
    assert language_type_change_plan(doc, "foreign", position=1, changes={"type": {"value": 1, "text": "英文"}}) is None
    # Different type returns merged full create changes
    plan = language_type_change_plan(doc, "foreign", position=1, changes={"type": {"value": 2, "text": "日文"}})
    assert plan is not None
    assert plan["type"]["value"] == 2
    assert plan["listening"]["value"] == 3

    # Linked certificates rejected
    doc_cert = _lang_doc()
    doc_cert["language"]["formData"]["languages"]["foreign"][0]["certificate"] = [{"id": 99}]
    with pytest.raises(UnsupportedWrite, match="linked certificates"):
        language_type_change_plan(doc_cert, "foreign", position=1, changes={"type": {"value": 2, "text": "日文"}})

    # Colliding type rejected
    doc_dup = _lang_doc()
    second = deepcopy(doc_dup["language"]["formData"]["languages"]["foreign"][0])
    second["type"] = {"value": 2, "text": "日文"}
    second["sort"] = 2
    doc_dup["language"]["formData"]["languages"]["foreign"].append(second)
    with pytest.raises(UnsupportedWrite, match="collide"):
        language_type_change_plan(doc_dup, "foreign", position=1, changes={"type": {"value": 2, "text": "日文"}})


def test_p1_01_language_type_change_two_step_success():
    tx = _FakeLangTransport(_lang_doc())
    client = Resume104Client(transport=tx)
    res = asyncio.run(client.mutate_language(
        "123", "foreign", "update",
        position=1,
        changes={"type": {"value": 2, "text": "日文"}},
        expected_timestamp=1001,
    ))
    assert res["verified"] is True
    assert res["type_changed"] is True
    assert res["atomic"] is False
    assert res["steps"] == ["create", "delete"]
    assert [m for m, _, _ in tx.calls] == ["POST", "DELETE"]
    remaining = tx.doc["language"]["formData"]["languages"]["foreign"]
    assert len(remaining) == 1
    assert remaining[0]["type"]["value"] == 2


def test_p1_01_language_type_change_rejects_full_capacity():
    doc = _lang_doc()
    second = deepcopy(doc["language"]["formData"]["languages"]["foreign"][0])
    second["type"] = {"value": 2, "text": "日文"}
    second["sort"] = 2
    doc["language"]["formData"]["languages"]["foreign"].append(second)
    tx = _FakeLangTransport(doc)  # capacity is 2
    client = Resume104Client(transport=tx)
    with pytest.raises(UnsupportedWrite, match="site record limit"):
        asyncio.run(client.mutate_language(
            "123", "foreign", "update",
            position=1,
            changes={"type": {"value": 3, "text": "韓文"}},
            expected_timestamp=1001,
        ))
    assert tx.calls == []


def test_p1_01_language_type_change_partial_write_on_delete_failure():
    tx = _FakeLangTransport(_lang_doc(), fail_delete=True)
    client = Resume104Client(transport=tx)
    with pytest.raises(PartialWriteError) as exc_info:
        asyncio.run(client.mutate_language(
            "123", "foreign", "update",
            position=1,
            changes={"type": {"value": 2, "text": "日文"}},
            expected_timestamp=1001,
        ))
    assert exc_info.value.verified_sections == ["language.create"]
    assert exc_info.value.failed_section == "language.delete"


# ---------------------------------------------------------------------------
# P1-04: Non-adjacent insertion sort for SKILL and EDUCATION
# ---------------------------------------------------------------------------

def _skill_doc(names: list[str]) -> dict:
    return {
        "skill": {
            "formData": {
                "skills": [
                    {"name": name, "desc": f"desc-{name}", "tag": [], "sort": i + 1}
                    for i, name in enumerate(names)
                ],
                "themeChoose": {"selectedTheme": {"value": 1, "text": "經典"}},
            }
        }
    }


def _edu_doc(names: list[str]) -> dict:
    return {
        "education": {
            "formData": {
                "educations": [
                    {
                        "name": name,
                        "schoolId": "",
                        "highest": {"value": 3, "text": "大學"},
                        "status": {"value": 1, "text": "畢業"},
                        "inSchoolStatus": {},
                        "region": {"value": 1, "text": "台灣"},
                        "foreign": [],
                        "departments": [{"name": "CS", "type": [{"no": "3001001001", "des": "資訊工程"}]}],
                        "duration": {
                            "startYear": "2018",
                            "startMonth": {"value": 9, "text": "9月"},
                            "endYear": "2022",
                            "endMonth": {"value": 6, "text": "6月"},
                        },
                        "sort": i + 1,
                    }
                    for i, name in enumerate(names)
                ],
                "themeChoose": {"selectedTheme": {"value": 1, "text": "經典"}},
            }
        }
    }


def test_p1_04_skill_and_education_non_adjacent_insertion_sort():
    assert {"portfolio", "skill", "education"} <= INSERTION_SORT_SECTIONS
    before_sk = _skill_doc(["A", "B", "C"])
    body_13 = sort_body(before_sk, "skill", from_position=1, to_position=3)
    assert body_13 == {"blockValueList": {"skill": {"skills": {"sort": {"from": 1, "to": 3}}}}}
    after_sk_13 = _skill_doc(["B", "C", "A"])
    assert verify_sort(before_sk, after_sk_13, "skill", from_position=1, to_position=3) is True
    # Swap semantics (C, B, A) must NOT verify as insertion
    assert verify_sort(before_sk, _skill_doc(["C", "B", "A"]), "skill", from_position=1, to_position=3) is False

    # Reverse move 3 -> 1
    assert verify_sort(after_sk_13, before_sk, "skill", from_position=3, to_position=1) is True

    # Education 1 -> 3 and 3 -> 1
    before_ed = _edu_doc(["U1", "U2", "U3"])
    after_ed_13 = _edu_doc(["U2", "U3", "U1"])
    assert sort_body(before_ed, "education", from_position=1, to_position=3) == {
        "blockValueList": {"education": {"educations": {"sort": {"from": 1, "to": 3}}}}
    }
    assert verify_sort(before_ed, after_ed_13, "education", from_position=1, to_position=3) is True
    assert verify_sort(after_ed_13, before_ed, "education", from_position=3, to_position=1) is True


# ---------------------------------------------------------------------------
# P1-06 & P1-07: Resume lifecycle (rename, duplicate, delete)
# ---------------------------------------------------------------------------

def test_p1_06_resume_name_validation():
    assert validate_resume_name("Backend Engineer 2026") == "Backend Engineer 2026"
    assert rename_resume_body("My Resume") == {"resumeName": "My Resume"}
    for bad in ("", "   ", " leading", "trailing ", "a/b", "bad<tag>", "x" * 51, 123):
        with pytest.raises(UnsupportedWrite):
            validate_resume_name(bad)


def test_p1_07_lifecycle_verifiers_including_copy_suffix():
    before = [{"versionNo": "10", "title": "Main"}, {"versionNo": "20", "title": "Alt"}]
    after_ren = [{"versionNo": "10", "title": "Main"}, {"versionNo": "20", "title": "Renamed"}]
    assert verify_resume_renamed(before, after_ren, version="20", title="Renamed") is True
    assert verify_resume_renamed(before, after_ren, version="20", title="Other") is False

    # Live 104 appends " (複製)" to copied titles
    after_dup_suffix = [*before, {"versionNo": "30", "title": "CopyTitle (複製)"}]
    after_dup_exact = [*before, {"versionNo": "30", "title": "CopyTitle"}]
    assert verify_resume_duplicated(before, after_dup_suffix, new_version="30", title="CopyTitle") is True
    assert verify_resume_duplicated(before, after_dup_exact, new_version="30", title="CopyTitle") is True
    assert verify_resume_duplicated(before, after_dup_suffix, new_version="30", title="Wrong") is False

    after_del = [{"versionNo": "10", "title": "Main"}]
    assert verify_resume_deleted(before, after_del, version="20") is True
    assert verify_resume_deleted(before, before, version="20") is False


class _FakeLifecycleTransport:
    def __init__(self, overview: list[dict], *, append_copy_suffix: bool = True):
        self.overview = deepcopy(overview)
        self.append_copy_suffix = append_copy_suffix
        self._profile_version: str | None = None
        self.primed_versions: list[str] = []
        self.calls: list[tuple[str, str, dict | None, dict | None]] = []

    async def get_json(self, path: str, *, params: dict | None = None) -> dict:
        if path == "/profile/ajax/overview":
            return {"data": {"formData": {"overview": deepcopy(self.overview)}}}
        if path == "/profile/ajax/inputField":
            return {"data": {"resume": {"count": 7, "name": {"maxLength": 50}}}}
        if path == "/profile/ajax/resumeByBlock":
            vno = str((params or {}).get("vno"))
            self._profile_version = "primed-v1"
            self.primed_versions.append(vno)
            return {"data": {"resume": {"vno": vno}, "resumeTimestamp": 500}}
        raise AssertionError(f"Unexpected GET {path}")

    async def request(self, method: str, path: str, *, params: dict | None = None, json_data: dict | None = None) -> _FakeResponse:
        if not self._profile_version:
            raise VerificationError("104-profile-ver not observed on GET; not submitted")
        self.calls.append((method, path, deepcopy(params), deepcopy(json_data)))
        if method == "POST" and path == "/profile/ajax/renameResume":
            vno = str(params["vno"])
            for item in self.overview:
                if str(item["versionNo"]) == vno:
                    item["title"] = json_data["resumeName"]
            return _FakeResponse(200, {"data": {"status": "SUCCESS"}})
        if method == "POST" and path == "/profile/ajax/createResume":
            new_vno = "999"
            title = json_data["resumeName"]
            if self.append_copy_suffix:
                title = f"{title} (複製)"
            self.overview.append({"versionNo": new_vno, "title": title})
            return _FakeResponse(200, {"data": {"status": "SUCCESS", "resultData": {"versionNo": new_vno}}})
        if method == "DELETE" and path == "/profile/ajax/deleteResume":
            vno = str(params["vno"])
            self.overview = [x for x in self.overview if str(x["versionNo"]) != vno]
            return _FakeResponse(200, {"data": {"status": "SUCCESS"}})
        raise AssertionError(f"Unexpected {method} {path}")


def test_p1_06_and_p1_07_client_end_to_end_and_guards():
    tx = _FakeLifecycleTransport([{"versionNo": "10", "title": "Main"}])
    client = Resume104Client(transport=tx)

    # Duplicate primes 104-profile-ver and unwraps BrowserResponse + " (複製)" suffix
    dup = asyncio.run(client.duplicate_resume("10", title="Draft"))
    assert dup["verified"] is True
    assert dup["resume_id"] == "999"
    assert dup["title"] == "Draft (複製)"
    assert tx.primed_versions == ["10"]

    # Rename with expected_timestamp conflict rejected
    with pytest.raises(ConflictError):
        asyncio.run(client.rename_resume("999", title="Renamed", expected_timestamp=111))

    # Rename succeeds
    ren = asyncio.run(client.rename_resume("999", title="Renamed", expected_timestamp=500))
    assert ren["verified"] is True
    assert ren["title"] == "Renamed"

    # Delete requires confirm_delete=True
    with pytest.raises(UnsupportedWrite, match="confirm_delete=True"):
        asyncio.run(client.delete_resume("999"))

    # Delete succeeds
    deleted = asyncio.run(client.delete_resume("999", confirm_delete=True))
    assert deleted["verified"] is True

    # Delete refuses last remaining resume
    with pytest.raises(UnsupportedWrite, match="last remaining"):
        asyncio.run(client.delete_resume("10", confirm_delete=True))

    # Missing resume raises ResumeNotFound
    with pytest.raises(ResumeNotFound):
        asyncio.run(client.rename_resume("404", title="Nope"))


def test_p1_07_duplicate_resume_body_guards():
    with pytest.raises(UnsupportedWrite):
        duplicate_resume_body("", title="Copy")
    with pytest.raises(UnsupportedWrite):
        duplicate_resume_body("10", title="Copy", resume_type=3)


# ---------------------------------------------------------------------------
# Section 3 Real-Site Bugfix Regressions
# ---------------------------------------------------------------------------

def test_section3_project_empty_dict_month_normalization():
    assert _month({}) == ""
    assert _month(None) == ""
    assert _month({"value": 5, "text": "5月"}) == 5
    doc = {
        "project": {
            "formData": {
                "projects": [
                    {
                        "name": "Ongoing",
                        "duration": {
                            "startYear": "2025",
                            "startMonth": {"value": 1, "text": "1月"},
                            "endYear": "",
                            "endMonth": {},
                        },
                        "isInProgress": True,
                        "introduction": "work",
                        "url": "",
                        "img": {"type": 0},
                        "sort": 1,
                    }
                ],
                "themeChoose": {"selectedTheme": {"value": 1, "text": "經典"}},
            }
        }
    }
    body = project_operation_body(doc, "update", position=1, changes={"name": "Ongoing Updated"})
    assert body["blockValueList"]["project"]["projects"][0]["duration"]["endMonth"] == ""


class _FakeBioSidebarTransport:
    def __init__(self, doc: dict):
        self.doc = deepcopy(doc)

    async def get_json(self, path: str, *, params: dict | None = None) -> dict:
        assert path == "/profile/ajax/resumeByBlock"
        return {"data": deepcopy(self.doc)}

    async def request(self, method: str, path: str, *, params: dict | None = None, json_data: dict | None = None) -> _FakeResponse:
        assert path == "/profile/ajax/resumeByBlock/bio"
        if method == "POST":
            self.doc["bio"]["formData"] = {"bio": deepcopy(json_data["blockValueList"]["bio"]["bio"])}
            self.doc["sidebar"].append({"id": "bio"})
        elif method == "DELETE":
            self.doc["bio"]["formData"] = {}
            self.doc["sidebar"] = [x for x in self.doc["sidebar"] if x.get("id") != "bio"]
        self.doc["resumeTimestamp"] += 1
        return _FakeResponse(200, {"data": {"status": "SUCCESS"}})


def test_section3_mutate_bio_allows_optional_sidebar_transition():
    doc = {
        "resume": {"vno": "10"},
        "resumeTimestamp": 100,
        "sidebar": [{"id": "info"}],
        "bio": {"formData": {}},
    }
    tx = _FakeBioSidebarTransport(doc)
    client = Resume104Client(transport=tx)
    cr = asyncio.run(client.mutate_bio(
        "10", "create", changes={"chi": "<p>Hello</p>", "eng": ""}, expected_timestamp=100,
    ))
    assert cr["verified"] is True
    assert {"id": "bio"} in tx.doc["sidebar"]

    clr = asyncio.run(client.mutate_bio("10", "clear", expected_timestamp=101))
    assert clr["verified"] is True
    assert {"id": "bio"} not in tx.doc["sidebar"]


# ---------------------------------------------------------------------------
# P1-01 Preflight Consumers (HTTP PUT & preview_native_batch)
# ---------------------------------------------------------------------------

def test_p1_01_batch_preflight_type_change_accounts_for_two_requests_and_capacity():
    from job_platforms.providers.tw104.batch_preflight import preview_native_batch

    tx = _FakeLangTransport(_lang_doc())
    client = Resume104Client(transport=tx)
    step = {
        "type": "record",
        "section": "language",
        "kind": "foreign",
        "action": "update",
        "position": 1,
        "changes": {"type": {"value": 2, "text": "日文"}},
    }
    plan = asyncio.run(preview_native_batch(client, "123", [step], expected_timestamp=1001))
    assert plan["network_write_sent"] is False
    assert plan["checked_first_step_write_request_upper_bound"] == 2
    assert tx.calls == []

    # When capacity is full (2/2), batch preflight must reject type-changing update
    full_doc = _lang_doc()
    second = deepcopy(full_doc["language"]["formData"]["languages"]["foreign"][0])
    second["type"] = {"value": 2, "text": "日文"}
    second["sort"] = 2
    full_doc["language"]["formData"]["languages"]["foreign"].append(second)
    full_client = Resume104Client(transport=_FakeLangTransport(full_doc))
    step_full = {**step, "changes": {"type": {"value": 3, "text": "韓文"}}}
    with pytest.raises(UnsupportedWrite, match="site record limit"):
        asyncio.run(preview_native_batch(full_client, "123", [step_full], expected_timestamp=1001))


def test_p1_01_http_put_language_type_change_preflight_and_capacity():
    from pathlib import Path
    import httpx
    from job_platforms.http_api import create_app
    from job_platforms.providers.tw104.auth import AuthConfig

    cfg = AuthConfig(credentials_file=Path("creds.json"), proxy_file=Path("proxies.txt"))
    token = "test-token-1234567890-abcdef1234"
    headers = {
        "Authorization": f"Bearer {token}",
        "If-Match": "1001",
        "Idempotency-Key": "idem-lang-type-change-0001",
    }

    async def _run():
        tx = _FakeLangTransport(_lang_doc())
        app = create_app(cfg, api_token=token, allow_experimental_writes=True)
        app.state.client = Resume104Client(transport=tx)
        app.state.idempotency_results = {}
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test",
        ) as tc:
            resp = await tc.put(
                "/v1/tw104/resumes/123/languages/foreign/1",
                headers=headers,
                json={"type": {"value": 2, "text": "日文"}},
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["verified"] is True
        assert body["type_changed"] is True
        assert body["atomic"] is False
        assert body["steps"] == ["create", "delete"]
        assert [m for m, _, _ in tx.calls] == ["POST", "DELETE"]

        # Capacity-full type change must fail preflight with 422 before any write
        full_doc = _lang_doc()
        second = deepcopy(full_doc["language"]["formData"]["languages"]["foreign"][0])
        second["type"] = {"value": 2, "text": "日文"}
        second["sort"] = 2
        full_doc["language"]["formData"]["languages"]["foreign"].append(second)
        tx_full = _FakeLangTransport(full_doc)
        app_full = create_app(cfg, api_token=token, allow_experimental_writes=True)
        app_full.state.client = Resume104Client(transport=tx_full)
        app_full.state.idempotency_results = {}
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app_full), base_url="http://test",
        ) as tc_full:
            resp_full = await tc_full.put(
                "/v1/tw104/resumes/123/languages/foreign/1",
                headers={**headers, "Idempotency-Key": "idem-lang-type-change-0002"},
                json={"type": {"value": 3, "text": "韓文"}},
            )
        assert resp_full.status_code == 422
        assert tx_full.calls == []

    asyncio.run(_run())
