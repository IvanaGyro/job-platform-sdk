"""104 CUSTOM unified guarded CRUD with media lifecycle & cross-theme conversion.

Covers all 5 CUSTOM themes (CLASSIC=1, BANNER=2, TEXT=3, IMAGE=4, MAGAZINE=5),
media upload/preserve/clear (IMAGE=1, LINK=3, NONE=0; S3 VIDEO=2 excluded),
and cross-theme conversion on existing slots.
Source: production Vuex 4228.postData(), theme constants 5255, and live
104 GET/POST/PUT/DELETE read-back verification (2026-12-14).
"""
from __future__ import annotations

import base64
import binascii
from copy import deepcopy
from typing import Any

from job_platforms.core.errors import UnsupportedWrite
from .custom_text_contract import _slot, _safe_text, _safe_html, custom_delete_body
from .custom_themes import _duration, _url

RICH_THEMES = {1: "CLASSIC", 2: "BANNER", 3: "TEXT", 4: "IMAGE", 5: "MAGAZINE"}
_SINGLE_CONTENT_THEMES = frozenset({1, 2})
_IMAGE_EXTS = frozenset({"png", "jpg", "jpeg"})
_MAX_BINARY = 5 * 1024 * 1024
_FILE_EMPTY = frozenset({
    "content", "ext", "url", "src", "fileId", "thumbnailStatus",
    "thumbnailUrl", "thumbnailFileId",
})
_DATE_KEYS = frozenset({"startYear", "startMonth", "endYear", "endMonth"})


def _parse_month(val: Any) -> int:
    if val in ("", {}, None):
        return 0
    if isinstance(val, dict):
        if "value" in val and type(val["value"]) is int:
            val = val["value"]
        else:
            raise UnsupportedWrite("104 CUSTOM rich month object unsupported")
    if type(val) is not int or not 0 <= val <= 12:
        raise UnsupportedWrite("104 CUSTOM rich month unsupported")
    return val


def _parse_progress(raw: Any) -> bool:
    if type(raw) is bool:
        return raw
    if type(raw) is int and raw in (0, 1):
        return bool(raw)
    if raw == []:
        return False
    if raw in (["1"], [1]):
        return True
    raise UnsupportedWrite("104 CUSTOM rich progress value unsupported")


def _parse_duration(duration: Any, running: bool) -> dict:
    if (not isinstance(duration, dict) or not _DATE_KEYS <= duration.keys()
            or set(duration) - _DATE_KEYS - {"index", "durationGroup"}
            or duration.get("index", -1) not in (-1, None)
            or duration.get("durationGroup", {}) not in ({}, None)):
        raise UnsupportedWrite("104 CUSTOM rich date metadata unsupported")
    clean = {}
    for field in ("startYear", "endYear"):
        val = duration[field]
        if val in ({}, None):
            val = ""
        if type(val) is not str:
            raise UnsupportedWrite("104 CUSTOM rich year unsupported")
        clean[field] = val
    for field in ("startMonth", "endMonth"):
        clean[field] = _parse_month(duration[field])
    _duration(clean, running)
    if running and (clean["endYear"] or clean["endMonth"]):
        raise UnsupportedWrite("104 CUSTOM ongoing rich item retains unexpected end date")
    return clean


def _validate_existing_file(entry: Any) -> dict:
    if not isinstance(entry, dict) or type(entry.get("type")) is not int:
        raise UnsupportedWrite("104 CUSTOM rich file entry invalid")
    kind = entry["type"]
    if kind == 0:
        if (set(entry) - _FILE_EMPTY - {"type"}
                or any(v not in (None, "") for k, v in entry.items() if k != "type")):
            raise UnsupportedWrite("104 CUSTOM rich NONE file has unexpected metadata")
        return {"type": 0, "fileId": "", "url": ""}
    if kind == 1:
        file_id = entry.get("fileId")
        url = entry.get("url")
        if not isinstance(file_id, str) or not file_id or not isinstance(url, str) or not url:
            raise UnsupportedWrite("104 CUSTOM rich IMAGE file missing fileId/url")
        return {"type": 1, "fileId": file_id, "url": url}
    if kind == 3:
        url = entry.get("url")
        if not isinstance(url, str) or not url:
            raise UnsupportedWrite("104 CUSTOM rich LINK file missing url")
        return {"type": 3, "fileId": "", "url": _url(url, max_len=2048)}
    raise UnsupportedWrite("104 CUSTOM rich unsupported media type (VIDEO=2 excluded)")


def _existing_file_to_wire(existing: dict) -> dict:
    kind = existing["type"]
    if kind == 0:
        return {"type": 0, "content": "", "ext": ""}
    if kind == 1:
        return {"type": 1, "content": "", "ext": ""}
    if kind == 3:
        return {"type": 3, "content": existing["url"], "ext": ""}
    raise UnsupportedWrite("104 CUSTOM rich unsupported existing media type")


def _media_to_wire(
    media: Any, *, allow_link: bool, existing: dict | None = None,
) -> dict:
    if not isinstance(media, dict):
        raise UnsupportedWrite("104 CUSTOM rich media must be a dict")
    kind = media.get("type")
    if kind == "none":
        if set(media) != {"type"}:
            raise UnsupportedWrite("104 CUSTOM rich none media takes no extra fields")
        return {"type": 0, "content": "", "ext": ""}
    if kind == "keep":
        if set(media) != {"type"} or existing is None:
            raise UnsupportedWrite("104 CUSTOM rich keep media requires an existing slot")
        return _existing_file_to_wire(existing)
    if kind == "image":
        if set(media) != {"type", "content_base64", "ext"}:
            raise UnsupportedWrite("104 CUSTOM rich image requires content_base64 and ext")
        ext = media["ext"]
        b64 = media["content_base64"]
        if not isinstance(ext, str) or ext.lower() not in _IMAGE_EXTS:
            raise UnsupportedWrite("104 CUSTOM rich image ext must be png, jpg or jpeg")
        if not isinstance(b64, str) or not b64 or "," in b64:
            raise UnsupportedWrite("104 CUSTOM rich image content_base64 must be raw base64")
        if len(b64) > 4 * _MAX_BINARY // 3 + 64:
            raise UnsupportedWrite("104 CUSTOM rich image exceeds size limit")
        try:
            raw = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError):
            raise UnsupportedWrite("104 CUSTOM rich image base64 invalid") from None
        if not 8 <= len(raw) <= _MAX_BINARY:
            raise UnsupportedWrite("104 CUSTOM rich image size out of bounds")
        norm_ext = ext.lower()
        valid = (
            raw.startswith(b"\x89PNG\r\n\x1a\n")
            if norm_ext == "png"
            else (raw.startswith(b"\xff\xd8\xff") and raw.endswith(b"\xff\xd9"))
        )
        if not valid:
            raise UnsupportedWrite("104 CUSTOM rich image signature mismatch")
        return {"type": 1, "content": b64, "ext": norm_ext}
    if kind == "link":
        if not allow_link:
            raise UnsupportedWrite("104 CUSTOM IMAGE theme does not allow video links")
        if set(media) != {"type", "url"}:
            raise UnsupportedWrite("104 CUSTOM rich link requires url")
        url = _url(media["url"], max_len=2048)
        if not url:
            raise UnsupportedWrite("104 CUSTOM rich link url required")
        return {"type": 3, "content": url, "ext": ""}
    raise UnsupportedWrite("104 CUSTOM rich media type must be none, image, link or keep")


def _parse_standard_item(row: Any) -> dict:
    if not isinstance(row, dict) or set(row) != {
        "duration", "isInProgress", "introduction", "url", "file",
    }:
        raise UnsupportedWrite("104 CUSTOM content item shape unsupported")
    media = row["file"]
    if not isinstance(media, list) or len(media) != 1:
        raise UnsupportedWrite("104 CUSTOM content item expects 1 file entry")
    running = _parse_progress(row["isInProgress"])
    return {
        "duration": _parse_duration(row["duration"], running),
        "isInProgress": running,
        "introduction_html": _safe_html(row["introduction"]),
        "url": _url(row["url"]),
        "file": _validate_existing_file(media[0]),
    }


def rich_form(document: dict, *, slot: int) -> dict | None:
    """Parse any existing CUSTOM slot (themes 1..5) from 104 GET."""
    number = _slot(slot)
    if not isinstance(document, dict):
        raise UnsupportedWrite("104 CUSTOM rich resume missing")
    key = f"custom{number}"
    if key not in document:
        return None
    section = document[key]
    if not isinstance(section, dict) or set(section) != {"formData"}:
        raise UnsupportedWrite("104 CUSTOM rich native block unsupported")
    form = section["formData"]
    if not isinstance(form, dict) or set(form) != {"custom", "themeChoose"}:
        raise UnsupportedWrite("104 CUSTOM rich native form unsupported")
    custom, theme_group = form["custom"], form["themeChoose"]
    if not isinstance(custom, dict) or set(custom) != {"name", "sort", "content"}:
        raise UnsupportedWrite("104 CUSTOM rich title/sort/content unsupported")
    if type(custom["sort"]) is not int or custom["sort"] != number:
        raise UnsupportedWrite("104 CUSTOM rich sort mismatch")
    if (not isinstance(theme_group, dict)
            or not isinstance(theme_group.get("selectedTheme"), dict)):
        raise UnsupportedWrite("104 CUSTOM rich theme selection unsupported")
    theme = theme_group["selectedTheme"].get("value")
    if type(theme) is not int or theme not in RICH_THEMES:
        raise UnsupportedWrite("104 CUSTOM rich theme unsupported")
    rows = custom["content"]
    if not isinstance(rows, list):
        raise UnsupportedWrite("104 CUSTOM rich content not a list")
    title = _safe_text(custom["name"], "name", 30, required=True)
    if theme == 4:
        if len(rows) != 1 or not isinstance(rows[0], dict):
            raise UnsupportedWrite("104 CUSTOM IMAGE expects single content wrapper")
        files = rows[0].get("file")
        if not isinstance(files, list) or len(files) not in (1, 2):
            raise UnsupportedWrite("104 CUSTOM IMAGE expects 1 or 2 file slots")
        parsed_files = [_validate_existing_file(f) for f in files]
        if any(f["type"] not in (0, 1) for f in parsed_files):
            raise UnsupportedWrite("104 CUSTOM IMAGE file slot has non-image type")
        return {"slot": number, "name": title, "theme": 4, "files": parsed_files}
    if theme == 3:
        if len(rows) != 1:
            raise UnsupportedWrite("104 CUSTOM TEXT expects 1 content item")
        item = _parse_standard_item(rows[0])
        if item["file"]["type"] != 0:
            raise UnsupportedWrite("104 CUSTOM TEXT unexpected non-empty media")
        return {"slot": number, "name": title, "theme": 3, "items": [item]}
    expected_len = 2 if theme == 5 else 1
    if len(rows) != expected_len:
        raise UnsupportedWrite(
            f"104 CUSTOM {RICH_THEMES[theme]} expects exactly {expected_len} content item(s)"
        )
    return {
        "slot": number, "name": title, "theme": theme,
        "items": [_parse_standard_item(r) for r in rows],
    }


def _standard_item_to_wire(entry: Any, *, existing: dict | None) -> dict:
    if not isinstance(entry, dict):
        raise UnsupportedWrite("104 CUSTOM content item must be a dict")
    allowed_keys = {"duration", "isInProgress", "introduction_html", "url", "media"}
    if not set(entry) <= allowed_keys:
        raise UnsupportedWrite("104 CUSTOM content item has unknown fields")
    if existing is None:
        if set(entry) != allowed_keys:
            raise UnsupportedWrite("104 CUSTOM create/convert item requires all fields")
        in_progress = entry["isInProgress"]
        if type(in_progress) is not bool:
            raise UnsupportedWrite("104 CUSTOM isInProgress must be boolean")
        file_wire = _media_to_wire(entry["media"], allow_link=True, existing=None)
        return {
            "duration": _duration(entry["duration"], in_progress),
            "isInProgress": int(in_progress),
            "introduction": _safe_html(entry["introduction_html"]),
            "url": _url(entry["url"]),
            "file": [file_wire],
        }
    # Same-theme update: merge with existing item; omitted media preserves existing media.
    in_progress = entry.get("isInProgress", existing["isInProgress"])
    if type(in_progress) is not bool:
        raise UnsupportedWrite("104 CUSTOM isInProgress must be boolean")
    duration_in = entry.get("duration", existing["duration"])
    intro_in = entry.get("introduction_html", existing["introduction_html"])
    url_in = entry.get("url", existing["url"])
    if "media" in entry:
        file_wire = _media_to_wire(
            entry["media"], allow_link=True, existing=existing["file"],
        )
    else:
        file_wire = _existing_file_to_wire(existing["file"])
    return {
        "duration": _duration(duration_in, in_progress),
        "isInProgress": int(in_progress),
        "introduction": _safe_html(intro_in),
        "url": _url(url_in),
        "file": [file_wire],
    }


def _text_item_to_wire(entry: Any, *, existing: dict | None) -> dict:
    if not isinstance(entry, dict) or set(entry) != {"introduction_html"}:
        raise UnsupportedWrite("104 CUSTOM TEXT item requires only introduction_html")
    intro = _safe_html(entry["introduction_html"])
    if not intro:
        raise UnsupportedWrite("104 CUSTOM TEXT introduction_html required")
    return {
        "duration": {"startYear": "", "startMonth": "", "endYear": "", "endMonth": ""},
        "isInProgress": 0,
        "introduction": intro,
        "url": "",
        "file": [{"type": 0, "content": "", "ext": ""}],
    }


def _require_theme_in_options(theme: int, options: dict | None) -> None:
    opt_list = options.get("optionsCustomTheme") if isinstance(options, dict) else None
    if not isinstance(opt_list, list) or not any(
        type(x.get("value")) is int and x["value"] == theme
        for x in opt_list if isinstance(x, dict)
    ):
        raise UnsupportedWrite("104 CUSTOM theme not in current options")


def rich_operation_body(
    before: dict, action: str, *, slot: int,
    theme: int | None = None, name: str | None = None,
    contents: list[dict] | None = None, options: dict | None = None,
) -> dict:
    """Build native POST/PUT/DELETE payload for CUSTOM themes 1..5 (including conversion)."""
    number = _slot(slot)
    if action not in ("create", "update", "delete") or not isinstance(before, dict):
        raise UnsupportedWrite("104 CUSTOM rich action/resume unsupported")
    theme_changing = False
    if action == "create":
        if f"custom{number}" in before:
            raise UnsupportedWrite("104 CUSTOM rich slot already occupied")
        if type(theme) is not int or theme not in RICH_THEMES or name is None or contents is None:
            raise UnsupportedWrite("104 CUSTOM rich create requires theme, name and contents")
        _require_theme_in_options(theme, options)
        selected_theme = theme
        selected_name = _safe_text(name, "name", 30, required=True)
        original = None
    else:
        original = rich_form(before, slot=number)
        if original is None:
            raise UnsupportedWrite("104 CUSTOM rich slot absent")
        if action == "delete":
            if any(v is not None for v in (theme, name, contents)):
                raise UnsupportedWrite("104 CUSTOM rich delete takes no fields")
            return custom_delete_body(slot=number)
        if theme is not None:
            if type(theme) is not int or theme not in RICH_THEMES:
                raise UnsupportedWrite("104 CUSTOM rich target theme unsupported")
            if theme != original["theme"]:
                theme_changing = True
                _require_theme_in_options(theme, options)
                if contents is None:
                    raise UnsupportedWrite(
                        "104 CUSTOM cross-theme conversion requires explicit contents for target theme"
                    )
        if name is None and contents is None and not theme_changing:
            raise UnsupportedWrite("104 CUSTOM rich update requires changes")
        selected_theme = theme if theme is not None else original["theme"]
        selected_name = (
            original["name"] if name is None
            else _safe_text(name, "name", 30, required=True)
        )

    same_theme_original = original if (original is not None and not theme_changing) else None

    if selected_theme == 4:
        if contents is None:
            assert same_theme_original is not None
            wire_files = [_existing_file_to_wire(f) for f in same_theme_original["files"]]
        else:
            if not isinstance(contents, list) or len(contents) not in (1, 2):
                raise UnsupportedWrite("104 CUSTOM IMAGE expects 1 or 2 content entries")
            wire_files = []
            for idx, entry in enumerate(contents):
                if not isinstance(entry, dict) or set(entry) != {"media"}:
                    raise UnsupportedWrite("104 CUSTOM IMAGE entry requires only media")
                ex_file = (
                    same_theme_original["files"][idx]
                    if same_theme_original is not None and idx < len(same_theme_original["files"])
                    else None
                )
                wire_files.append(
                    _media_to_wire(entry["media"], allow_link=False, existing=ex_file)
                )
        if not any(f["type"] == 1 for f in wire_files):
            raise UnsupportedWrite("104 CUSTOM IMAGE requires at least one image")
        blocks = [{"file": wire_files}]
    elif selected_theme == 3:
        if contents is None:
            assert same_theme_original is not None
            blocks = [_text_item_to_wire(
                {"introduction_html": same_theme_original["items"][0]["introduction_html"]},
                existing=same_theme_original["items"][0],
            )]
        else:
            if not isinstance(contents, list) or len(contents) != 1:
                raise UnsupportedWrite("104 CUSTOM TEXT requires exactly 1 content item")
            blocks = [_text_item_to_wire(
                contents[0],
                existing=(same_theme_original["items"][0] if same_theme_original is not None else None),
            )]
    else:
        # CLASSIC=1, BANNER=2 (1 item) or MAGAZINE=5 (2 items)
        expected_count = 2 if selected_theme == 5 else 1
        if contents is None:
            assert same_theme_original is not None
            blocks = [_standard_item_to_wire({}, existing=item) for item in same_theme_original["items"]]
        else:
            if not isinstance(contents, list) or len(contents) != expected_count:
                raise UnsupportedWrite(
                    f"104 CUSTOM {RICH_THEMES[selected_theme]} requires exactly {expected_count} content item(s)"
                )
            blocks = [
                _standard_item_to_wire(
                    contents[i],
                    existing=(same_theme_original["items"][i] if same_theme_original is not None else None),
                )
                for i in range(expected_count)
            ]

    return {"blockValueList": {"custom": {
        "custom": {"name": selected_name, "sort": number, "content": blocks},
        "themeChoose": {"selectedTheme": selected_theme},
    }}}


def _mask_rotating_custom(block: Any) -> Any:
    """Mask rotating 104 IMAGE signed tokens inside untouched sibling custom slots."""
    copy = deepcopy(block)
    if not isinstance(copy, dict):
        return copy
    form = copy.get("formData")
    if not isinstance(form, dict):
        return copy
    custom = form.get("custom")
    if not isinstance(custom, dict) or not isinstance(custom.get("content"), list):
        return copy
    for row in custom["content"]:
        if not isinstance(row, dict) or not isinstance(row.get("file"), list):
            continue
        for f in row["file"]:
            if isinstance(f, dict) and f.get("type") == 1:
                if isinstance(f.get("fileId"), str) and f["fileId"].startswith("$$:v1:"):
                    f["fileId"] = "<rotating-token>"
                if isinstance(f.get("url"), str) and f["url"].startswith("/profile/images/"):
                    f["url"] = "<rotating-url>"
    return copy


def _file_matches_expected(got: dict, expected_wire: dict) -> bool:
    kind = expected_wire["type"]
    if got["type"] != kind:
        return False
    if kind == 0:
        return got["fileId"] == "" and got["url"] == ""
    if kind == 1:
        return bool(got["fileId"]) and got["url"].startswith("/profile/images/")
    if kind == 3:
        return got["url"] == expected_wire["content"]
    return False


def is_custom_same_type_image_replacement(
    before: dict, action: str, *, slot: int, body: dict,
) -> bool:
    """True when UPDATE uploads a new image over an existing type=1 image slot."""
    if action != "update":
        return False
    try:
        number = _slot(slot)
        old = rich_form(before, slot=number)
        if old is None:
            return False
        desired = body["blockValueList"]["custom"]
        want_theme = desired["themeChoose"]["selectedTheme"]
        want_content = desired["custom"]["content"]
        if want_theme == 4:
            old_files = (
                old["files"] if old["theme"] == 4
                else [item["file"] for item in old["items"]]
            )
            want_files = want_content[0]["file"]
            for idx, exp in enumerate(want_files):
                if (
                    exp.get("type") == 1 and exp.get("content")
                    and idx < len(old_files) and old_files[idx].get("type") == 1
                ):
                    return True
            return False
        old_files = (
            old["files"] if old["theme"] == 4
            else [item["file"] for item in old["items"]]
        )
        for idx, w_item in enumerate(want_content):
            exp = w_item["file"][0]
            if (
                exp.get("type") == 1 and exp.get("content")
                and idx < len(old_files) and old_files[idx].get("type") == 1
            ):
                return True
        return False
    except (UnsupportedWrite, KeyError, TypeError, IndexError):
        return False


def verify_rich_mutation(
    before: dict, after: dict, action: str, *, slot: int, body: dict,
) -> bool:
    """Verify target CUSTOM slot (themes 1..5) and untouched sibling custom slots."""
    number = _slot(slot)
    target = f"custom{number}"
    if not isinstance(before, dict) or not isinstance(after, dict):
        return False
    slots = {f"custom{i}" for i in range(1, 7)}
    old_set = set(before) & slots
    new_set = set(after) & slots
    if any(
        _mask_rotating_custom(before.get(k)) != _mask_rotating_custom(after.get(k))
        for k in old_set | new_set if k != target
    ):
        return False
    if action == "delete":
        return target in old_set and target not in new_set
    if (action == "create" and (target in old_set or new_set != old_set | {target})) or (
        action == "update" and (target not in old_set or target not in new_set)
    ):
        return False
    if is_custom_same_type_image_replacement(before, action, slot=number, body=body):
        # Reject an unchanged read-back when an image replacement was requested.
        if (
            after.get(target) == before.get(target)
            and before.get("resumeTimestamp") == after.get("resumeTimestamp")
        ):
            return False
    try:
        got = rich_form(after, slot=number)
        desired = body["blockValueList"]["custom"]
        want_custom = desired["custom"]
        want_theme = desired["themeChoose"]["selectedTheme"]
        if got is None or got["name"] != want_custom["name"] or got["theme"] != want_theme:
            return False
        if want_theme == 4:
            want_files = want_custom["content"][0]["file"]
            got_files = got["files"]
            if len(got_files) < len(want_files):
                return False
            for idx, exp in enumerate(want_files):
                if not _file_matches_expected(got_files[idx], exp):
                    return False
            for extra in got_files[len(want_files):]:
                if extra["type"] != 0:
                    return False
            return True
        want_items = want_custom["content"]
        got_items = got["items"]
        if len(got_items) != len(want_items):
            return False
        for g_item, w_item in zip(got_items, want_items):
            if int(g_item["isInProgress"]) != w_item["isInProgress"]:
                return False
            if _duration(g_item["duration"], g_item["isInProgress"]) != w_item["duration"]:
                return False
            if g_item["introduction_html"] != w_item["introduction"]:
                return False
            if g_item["url"] != w_item["url"]:
                return False
            if not _file_matches_expected(g_item["file"], w_item["file"][0]):
                return False
        return True
    except (UnsupportedWrite, KeyError, TypeError, ValueError):
        return False
