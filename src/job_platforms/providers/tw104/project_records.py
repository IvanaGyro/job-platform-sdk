"""104 PROJECT native CRUD with image/video/video-link media support (P0-09 & P0-09b).

Source: public 104 frontend module 1d22 postData(), uploadSignature (oc),
oriDoc S3 POST (ic), and live 104 GET/POST/PUT/DELETE.
Supports:
  - No-media records (file.type=0)
  - Cover image upload/replace/preserve/clear (file.type=1, PNG/JPEG base64)
  - S3 binary video upload/replace/preserve/clear (file.type=2, MP4/MOV via uploadSignature + ori.doc.104.com.tw)
  - Video link attach/replace/preserve/clear (file.type=3, YouTube/Facebook/Vimeo URL)
  - Safe preservation of existing image/video/link media on text-only UPDATE
  - Deletion and exact empty-block restoration
"""
from __future__ import annotations

import base64
from copy import deepcopy
from datetime import date
from typing import Any
from urllib.parse import urlsplit

from job_platforms.core.errors import UnsupportedWrite

FORM_FIELDS = frozenset({"name", "duration", "isInProgress", "introduction", "url"})
EDITABLE_FIELDS = FORM_FIELDS | {"media"}
GET_FIELDS = FORM_FIELDS | {"sort", "img"}
DURATION_FIELDS = frozenset({"startYear", "startMonth", "endYear", "endMonth"})
MAX_IMAGE_BYTES = 5 * 1024 * 1024
IMAGE_EXTS = frozenset({"png", "jpg", "jpeg"})
MAX_VIDEO_BYTES = 10 * 1024 * 1024
VIDEO_MIME_BY_EXT = {"mp4": "video/mp4", "mov": "video/quicktime"}


def _text(value: Any, field: str, max_chars: int, *, required: bool = False) -> str:
    if (not isinstance(value, str) or len(value) > max_chars
            or (required and not value.strip())):
        raise UnsupportedWrite(f"104 PROJECT invalid {field}")
    return value


def _month(value: Any) -> str | int | None:
    if value is None or value == "" or value == {}:
        return ""
    if isinstance(value, dict):
        if "value" not in value:
            raise UnsupportedWrite("104 PROJECT month selector has no value")
        value = value["value"]
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise UnsupportedWrite("104 PROJECT invalid month")
    if str(value) == "":
        return ""
    try:
        number = int(value)
    except ValueError:
        raise UnsupportedWrite("104 PROJECT month not numeric") from None
    if not 1 <= number <= 12:
        raise UnsupportedWrite("104 PROJECT month out of range")
    return value


def _year(value: Any) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise UnsupportedWrite("104 PROJECT invalid year")
    text = str(value)
    if len(text) != 4 or not text.isdecimal():
        raise UnsupportedWrite("104 PROJECT year must be four digits")
    if not 1900 <= int(text) <= date.today().year + 2:
        raise UnsupportedWrite("104 PROJECT year outside conservative range")
    return text


def _progress(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value in (0, 1) and isinstance(value, int):
        return bool(value)
    if isinstance(value, list) and len(value) <= 1:
        return bool(value)
    raise UnsupportedWrite("104 PROJECT unsupported in-progress state")


def _validate_http_url(url: str, field: str, max_chars: int = 200) -> str:
    _text(url, field, max_chars, required=True)
    parts = urlsplit(url)
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        raise UnsupportedWrite(f"104 PROJECT {field} must be http(s)")
    return url


def _validate_image_media(media: dict) -> dict:
    if set(media) != {"type", "content_base64", "ext"}:
        raise UnsupportedWrite("104 PROJECT image media requires content_base64 and ext")
    ext = media["ext"]
    b64 = media["content_base64"]
    if not isinstance(ext, str) or ext.lower() not in IMAGE_EXTS:
        raise UnsupportedWrite("104 PROJECT image ext must be png, jpg or jpeg")
    if not isinstance(b64, str) or not b64 or "," in b64:
        raise UnsupportedWrite("104 PROJECT image content_base64 must be raw base64")
    try:
        raw = base64.b64decode(b64, validate=True)
    except Exception:
        raise UnsupportedWrite("104 PROJECT image content_base64 is invalid") from None
    if not 8 <= len(raw) <= MAX_IMAGE_BYTES:
        raise UnsupportedWrite("104 PROJECT image size out of bounds")
    ext_low = ext.lower()
    if ext_low == "png" and not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise UnsupportedWrite("104 PROJECT invalid PNG signature")
    if ext_low in ("jpg", "jpeg") and not (
        raw[:3] == b"\xff\xd8\xff" and raw.endswith(b"\xff\xd9")
    ):
        raise UnsupportedWrite("104 PROJECT invalid JPEG signature")
    return {"type": 1, "content": b64, "ext": ext_low}


def extract_project_video_upload(changes: Any) -> dict | None:
    """Validate and extract a binary video payload if media.type == 'video'."""
    if not isinstance(changes, dict):
        return None
    media = changes.get("media")
    if not isinstance(media, dict) or not isinstance(media.get("type"), str):
        return None
    if media["type"].lower() != "video":
        return None
    if set(media) != {"type", "filename", "content_base64", "ext"}:
        raise UnsupportedWrite(
            "104 PROJECT video media requires filename, content_base64 and ext"
        )
    filename = media["filename"]
    ext = media["ext"]
    b64 = media["content_base64"]
    if (
        not isinstance(filename, str) or not filename or len(filename) > 120
        or any(ch in filename for ch in ("/", "\\", "\x00", "\r", "\n"))
    ):
        raise UnsupportedWrite("104 PROJECT video filename invalid")
    if not isinstance(ext, str) or ext.lower() not in VIDEO_MIME_BY_EXT:
        raise UnsupportedWrite("104 PROJECT video ext must be mp4 or mov")
    ext_low = ext.lower()
    if "." not in filename or filename.rsplit(".", 1)[-1].lower() != ext_low:
        raise UnsupportedWrite("104 PROJECT video filename extension mismatch")
    if not isinstance(b64, str) or not b64 or "," in b64:
        raise UnsupportedWrite("104 PROJECT video content_base64 must be raw base64")
    try:
        raw = base64.b64decode(b64, validate=True)
    except Exception:
        raise UnsupportedWrite("104 PROJECT video content_base64 is invalid") from None
    if not 16 <= len(raw) <= MAX_VIDEO_BYTES:
        raise UnsupportedWrite("104 PROJECT video size out of bounds")
    if raw[4:8] != b"ftyp":
        raise UnsupportedWrite("104 PROJECT invalid MP4/MOV ftyp signature")
    return {
        "filename": filename,
        "ext": ext_low,
        "content_type": VIDEO_MIME_BY_EXT[ext_low],
        "content": raw,
    }


def _media_to_wire(
    media: Any, *, uploaded_video: tuple[str, str] | None = None,
) -> dict:
    if not isinstance(media, dict) or not isinstance(media.get("type"), str):
        raise UnsupportedWrite("104 PROJECT media must be an object with string type")
    kind = media["type"].lower()
    if kind == "none":
        if set(media) != {"type"}:
            raise UnsupportedWrite("104 PROJECT none media accepts no extra fields")
        return {"type": 0, "content": "", "ext": ""}
    if kind == "image":
        return _validate_image_media(media)
    if kind == "video":
        extract_project_video_upload({"media": media})
        if (
            uploaded_video is None
            or not isinstance(uploaded_video[0], str) or not uploaded_video[0]
            or uploaded_video[1] not in VIDEO_MIME_BY_EXT
        ):
            raise UnsupportedWrite(
                "104 PROJECT video media requires S3 upload signature result"
            )
        return {"type": 2, "content": uploaded_video[0], "ext": uploaded_video[1]}
    if kind == "link":
        if set(media) != {"type", "url"}:
            raise UnsupportedWrite("104 PROJECT link media requires only url")
        url = _validate_http_url(media["url"], "media.url", 200)
        return {"type": 3, "content": url, "ext": ""}
    raise UnsupportedWrite("104 PROJECT unsupported media type")


def _existing_img_to_wire(img: Any) -> dict:
    if not isinstance(img, dict) or isinstance(img.get("type"), bool) or not isinstance(img.get("type"), int):
        raise UnsupportedWrite("104 PROJECT unknown media object")
    kind = img["type"]
    if kind == 0:
        if set(img) - {
            "type", "fileId", "url", "thumbnailStatus", "thumbnailUrl", "ext",
        } or any(k != "type" and v not in (None, "") for k, v in img.items()):
            raise UnsupportedWrite(
                "104 PROJECT NONE media has nonempty or unexpected attachment data"
            )
        return {"type": 0, "content": ""}
    if kind == 1:
        file_id = img.get("fileId")
        url = img.get("url")
        if not isinstance(file_id, str) or not file_id or not isinstance(url, str) or not url:
            raise UnsupportedWrite("104 PROJECT existing image metadata incomplete")
        # Live-verified on 104: PUT with {type:1, content:"", ext:""} preserves
        # the existing uploaded cover image without wiping or re-uploading.
        return {"type": 1, "content": "", "ext": ""}
    if kind == 2:
        file_id = img.get("fileId")
        if not isinstance(file_id, str) or not file_id:
            raise UnsupportedWrite("104 PROJECT existing video metadata incomplete")
        # Live-verified on 104: PUT with {type:2, content:"", ext:""} preserves
        # the existing uploaded S3 video without wiping or re-uploading.
        return {"type": 2, "content": "", "ext": ""}
    if kind == 3:
        url = img.get("url")
        if not isinstance(url, str) or not url:
            raise UnsupportedWrite("104 PROJECT existing link URL missing")
        _validate_http_url(url, "img.url", 200)
        return {"type": 3, "content": url, "ext": ""}
    raise UnsupportedWrite("104 PROJECT media editing requires a separate verified adapter")


def _fields(data: Any, *, first: bool) -> dict:
    if not isinstance(data, dict):
        raise UnsupportedWrite("104 PROJECT unsupported editable field set")
    keys = set(data)
    if keys - EDITABLE_FIELDS:
        raise UnsupportedWrite("104 PROJECT unsupported editable field set")
    if first and not FORM_FIELDS <= keys:
        raise UnsupportedWrite("104 PROJECT unsupported editable field set")
    if not first and not keys:
        raise UnsupportedWrite("104 PROJECT changes are empty")
    values = deepcopy(data)
    if "name" in values:
        _text(values["name"], "name", 120, required=True)
    if "introduction" in values:
        _text(values["introduction"], "introduction", 4000)
    if "url" in values:
        url = _text(values["url"], "url", 200)
        if url:
            _validate_http_url(url, "url", 200)
    if "isInProgress" in values:
        values["isInProgress"] = _progress(values["isInProgress"])
    if "duration" in values:
        duration = values["duration"]
        if not isinstance(duration, dict) or set(duration) != DURATION_FIELDS:
            raise UnsupportedWrite("104 PROJECT duration must have four fields")
        values["duration"] = {
            "startYear": _year(duration["startYear"]),
            "startMonth": _month(duration["startMonth"]),
            "endYear": _year(duration["endYear"]),
            "endMonth": _month(duration["endMonth"]),
        }
    return values


def project_record(value: Any) -> dict:
    if not isinstance(value, dict) or set(value) != GET_FIELDS:
        raise UnsupportedWrite("104 PROJECT populated GET shape unverified")
    position = value.get("sort")
    if isinstance(position, bool) or not isinstance(position, int) or position < 1:
        raise UnsupportedWrite("104 PROJECT invalid sort")
    _fields({k: value[k] for k in FORM_FIELDS}, first=True)
    image = value["img"]
    if not isinstance(image, dict) or isinstance(image.get("type"), bool) or not isinstance(image.get("type"), int):
        raise UnsupportedWrite("104 PROJECT unknown media object")
    return deepcopy(value)


def project_records(doc: dict) -> list[dict]:
    try:
        form = doc["project"]["formData"]
    except (KeyError, TypeError) as exc:
        raise UnsupportedWrite("104 PROJECT section missing") from exc
    if not isinstance(form, dict):
        raise UnsupportedWrite("104 PROJECT formData invalid")
    if not form:
        return []
    if set(form) != {"projects", "themeChoose"}:
        raise UnsupportedWrite("104 PROJECT unexpected form fields")
    theme = form["themeChoose"]
    if not isinstance(theme, dict) or not isinstance(theme.get("selectedTheme"), dict):
        raise UnsupportedWrite("104 PROJECT selectedTheme missing")
    option = theme["selectedTheme"].get("value")
    if isinstance(option, bool) or not isinstance(option, int) or option < 1:
        raise UnsupportedWrite("104 PROJECT invalid theme")
    if not isinstance(form["projects"], list):
        raise UnsupportedWrite("104 PROJECT records not an array")
    rows = [project_record(x) for x in form["projects"]]
    numbers = [x["sort"] for x in rows]
    forward = list(range(1, len(rows) + 1))
    if numbers != forward and numbers != forward[::-1]:
        raise UnsupportedWrite("104 PROJECT sort identifiers unsupported")
    return rows


def _theme(doc: dict, options: dict | None) -> int:
    form = doc["project"]["formData"]
    if form:
        return form["themeChoose"]["selectedTheme"]["value"]
    if not isinstance(options, dict):
        raise UnsupportedWrite("104 PROJECT needs default theme options")
    choices = options.get("optionsProjectTheme")
    if not isinstance(choices, list) or not choices:
        raise UnsupportedWrite("104 PROJECT no themes available")
    first = choices[0]
    if (not isinstance(first, dict) or isinstance(first.get("value"), bool)
            or not isinstance(first.get("value"), int) or first["value"] < 1):
        raise UnsupportedWrite("104 PROJECT initial theme invalid")
    return first["value"]


def _wire_fields(data: dict, *, file_obj: dict, include_sort: bool) -> dict:
    value = _fields({k: data[k] for k in FORM_FIELDS}, first=True)
    duration = value["duration"]
    if value["isInProgress"]:
        duration["endYear"] = ""
        duration["endMonth"] = ""
    result = {
        "name": value["name"],
        "duration": duration,
        "isInProgress": int(value["isInProgress"]),
        "introduction": value["introduction"],
        "url": value["url"],
        "file": deepcopy(file_obj),
    }
    if include_sort:
        result["sort"] = data["sort"]
    return result


def project_operation_body(
    doc: dict, action: str, *, changes: dict | None = None,
    position: int | None = None, options: dict | None = None,
    uploaded_video: tuple[str, str] | None = None,
) -> dict:
    if action not in ("create", "update", "delete"):
        raise UnsupportedWrite("104 PROJECT action unsupported")
    existing = project_records(doc)
    if action == "create" and len(existing) >= 6:
        raise UnsupportedWrite("104 PROJECT editor permits at most 6 entries")
    if action == "delete":
        if (changes is not None or isinstance(position, bool)
                or not isinstance(position, int)
                or position not in {x["sort"] for x in existing}):
            raise UnsupportedWrite("104 PROJECT delete requires current sort")
        return {"blockValueList": {"project": {"projects": {"sort": [position]}}}}
    if action == "create":
        if position is not None:
            raise UnsupportedWrite("104 PROJECT create does not accept a sort")
        editable = _fields(changes, first=True)
        media = editable.pop("media", None)
        file_obj = (
            _media_to_wire(media, uploaded_video=uploaded_video)
            if media is not None
            else {"type": 0, "content": ""}
        )
        payload = _wire_fields(editable, file_obj=file_obj, include_sort=False)
    else:
        if isinstance(position, bool) or not isinstance(position, int):
            raise UnsupportedWrite("104 PROJECT update requires an existing sort")
        original = next((x for x in existing if x["sort"] == position), None)
        if original is None:
            raise UnsupportedWrite("104 PROJECT existing sort not found")
        fields = _fields(changes, first=False)
        media = fields.pop("media", None)
        file_obj = (
            _media_to_wire(media, uploaded_video=uploaded_video)
            if media is not None
            else _existing_img_to_wire(original["img"])
        )
        row = {**original, **fields}
        payload = _wire_fields(row, file_obj=file_obj, include_sort=True)
    return {"blockValueList": {"project": {
        "projects": [payload],
        "themeChoose": {"selectedTheme": _theme(doc, options)},
    }}}


def _normalize_sibling(row: dict) -> dict:
    """Compare sibling projects while masking rotating 104 IMAGE/VIDEO signed tokens."""
    copy = {k: deepcopy(v) for k, v in row.items() if k != "sort"}
    img = copy.get("img")
    if isinstance(img, dict) and img.get("type") in (1, 2):
        normalized = {}
        for k, v in img.items():
            if k == "fileId" and isinstance(v, str) and v.startswith("$$:v1:"):
                normalized[k] = "<rotating-token>"
            elif k == "url" and isinstance(v, str) and (
                v.startswith("/profile/images/") or v.startswith("https://")
            ):
                normalized[k] = "<rotating-url>"
            elif k == "thumbnailUrl" and isinstance(v, str) and v:
                normalized[k] = "<rotating-thumb>"
            else:
                normalized[k] = v
        copy["img"] = normalized
    return copy


def _row_matches_expected(row: dict, expected: dict, *, include_sort: bool) -> bool:
    if include_sort and row.get("sort") != expected.get("sort"):
        return False
    expected_file = expected["file"]
    img = row["img"]
    kind = expected_file["type"]
    if img.get("type") != kind:
        return False
    if kind == 0:
        if any(k != "type" and v not in (None, "") for k, v in img.items()):
            return False
    elif kind == 1:
        file_id = img.get("fileId")
        url = img.get("url")
        if (not isinstance(file_id, str) or not file_id
                or not isinstance(url, str) or not url.startswith("/profile/images/")):
            return False
    elif kind == 2:
        file_id = img.get("fileId")
        if not isinstance(file_id, str) or not file_id:
            return False
    elif kind == 3:
        if img.get("url") != expected_file["content"]:
            return False
    else:
        return False
    wire_no_file = _wire_fields(row, file_obj=expected_file, include_sort=include_sort)
    return wire_no_file == expected


def is_project_same_type_media_replacement(
    before: dict, action: str, *, body: dict, position: int | None,
) -> bool:
    """True when UPDATE uploads a new image/video over an existing same-type one.

    Because 104 returns opaque rotating fileId/URL tokens without a content hash,
    a GET read-back alone cannot prove pixel/byte identity on same-type media
    replacement.
    """
    if action != "update" or type(position) is not int:
        return False
    try:
        expected_file = body["blockValueList"]["project"]["projects"][0]["file"]
        kind = expected_file["type"]
        if kind not in (1, 2) or not expected_file.get("content"):
            return False
        old = next((x for x in project_records(before) if x["sort"] == position), None)
        return old is not None and old["img"].get("type") == kind
    except (UnsupportedWrite, KeyError, TypeError, IndexError):
        return False


def verify_project_operation(
    before: dict, after: dict, action: str, *,
    body: dict, position: int | None,
) -> bool:
    old, new = project_records(before), project_records(after)
    old_form, new_form = before["project"]["formData"], after["project"]["formData"]
    if old_form and new_form and old_form["themeChoose"] != new_form["themeChoose"]:
        return False
    if action == "create":
        if len(new) != len(old) + 1:
            return False
        expected = body["blockValueList"]["project"]["projects"][0]
        siblings = [_normalize_sibling(row) for row in old]
        for index, row in enumerate(new):
            if not _row_matches_expected(row, expected, include_sort=False):
                continue
            remaining = [_normalize_sibling(x) for j, x in enumerate(new) if j != index]
            if remaining == siblings:
                return True
        return False
    if action == "update":
        if len(new) != len(old):
            return False
        old_map = {x["sort"]: x for x in old}
        new_map = {x["sort"]: x for x in new}
        if old_map.keys() != new_map.keys() or position not in old_map:
            return False
        if any(_normalize_sibling(old_map[i]) != _normalize_sibling(new_map[i])
               for i in old_map if i != position):
            return False
        expected = body["blockValueList"]["project"]["projects"][0]
        expected_file = expected["file"]
        if (
            expected_file.get("type") in (1, 2)
            and not expected_file.get("content")
            and _normalize_sibling(old_map[position])["img"]
                != _normalize_sibling(new_map[position])["img"]
        ):
            return False
        if is_project_same_type_media_replacement(
            before, action, body=body, position=position,
        ):
            # Reject an unchanged read-back when a same-type media upload was requested.
            if (
                new_map[position]["img"] == old_map[position]["img"]
                and before.get("resumeTimestamp") == after.get("resumeTimestamp")
            ):
                return False
        return _row_matches_expected(
            new_map[position],
            expected,
            include_sort=True,
        )
    if action == "delete":
        if len(new) != len(old) - 1:
            return False
        if position not in {x["sort"] for x in old}:
            return False
        expected = [_normalize_sibling(x) for x in old if x["sort"] != position]
        return [_normalize_sibling(x) for x in new] == expected
    return False
