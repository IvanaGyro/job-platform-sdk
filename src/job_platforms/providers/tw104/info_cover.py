"""104 INFO personalCover (per-resume background cover) upload & delete helpers.

Reference: deployed 104 frontend module e465 (api/coverImage) and info header
cover uploader. Unlike personal avatar (/profile/ajax/upload/avatar, which is
account-wide with no vno), coverImage is strictly per-resume (?vno=<vno>):
  - POST /profile/ajax/upload/coverImage?vno=<vno>
    JSON body: {"type": 1|2|3, "content": <str>, "ext": <str>}
  - DELETE /profile/ajax/upload/coverImage?vno=<vno>
"""
from __future__ import annotations

import base64
from copy import deepcopy
from typing import Any
from urllib.parse import urlsplit

from job_platforms.core.errors import UnsupportedWrite

COVER_TYPE_NONE = 0
COVER_TYPE_IMAGE = 1
COVER_TYPE_VIDEO = 2
COVER_TYPE_LINK = 3

COVER_ACTIONS = frozenset({"set_image", "set_link", "set_video", "delete"})
ALLOWED_IMAGE_EXTS = frozenset({"jpg", "jpeg", "png", "gif"})
ALLOWED_VIDEO_EXTS = frozenset({"mp4", "mov", "webm"})
MAX_COVER_IMAGE_BYTES = 10 * 1024 * 1024
MAX_COVER_VIDEO_BYTES = 50 * 1024 * 1024


def native_info_cover(document: dict) -> dict:
    """Return a copy of info.formData.info.personalCover."""
    try:
        cover = document["info"]["formData"]["info"]["personalCover"]
    except (KeyError, TypeError) as exc:
        raise UnsupportedWrite("104 INFO does not contain native personalCover") from exc
    if not isinstance(cover, dict):
        raise UnsupportedWrite("104 INFO personalCover shape invalid")
    return deepcopy(cover)


def normalize_cover_image_ext(ext: str) -> str:
    if not isinstance(ext, str):
        raise UnsupportedWrite("104 personalCover image ext must be a string")
    cleaned = ext.strip().lower().lstrip(".")
    if cleaned not in ALLOWED_IMAGE_EXTS:
        raise UnsupportedWrite(
            "104 personalCover image ext must be one of jpg, jpeg, png, gif"
        )
    return cleaned


def cover_image_body(image_bytes: bytes, *, ext: str) -> dict[str, Any]:
    if not isinstance(image_bytes, (bytes, bytearray)) or not image_bytes:
        raise UnsupportedWrite("104 personalCover image bytes must be non-empty")
    if len(image_bytes) > MAX_COVER_IMAGE_BYTES:
        raise UnsupportedWrite("104 personalCover image exceeds 10 MB limit")
    normalized_ext = normalize_cover_image_ext(ext)
    encoded = base64.b64encode(bytes(image_bytes)).decode("ascii")
    return {
        "type": COVER_TYPE_IMAGE,
        "content": encoded,
        "ext": normalized_ext,
    }


def cover_link_body(url: str) -> dict[str, Any]:
    if not isinstance(url, str):
        raise UnsupportedWrite("104 personalCover link_url must be a string")
    cleaned = url.strip()
    parsed = urlsplit(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise UnsupportedWrite("104 personalCover link_url must be an http(s) URL")
    return {
        "type": COVER_TYPE_LINK,
        "content": cleaned,
        "ext": "",
    }


def cover_video_upload_spec(
    *, video_bytes: bytes, filename: str, content_type: str,
) -> dict[str, Any]:
    if not isinstance(video_bytes, (bytes, bytearray)) or not video_bytes:
        raise UnsupportedWrite("104 personalCover video bytes must be non-empty")
    if len(video_bytes) > MAX_COVER_VIDEO_BYTES:
        raise UnsupportedWrite("104 personalCover video exceeds 50 MB limit")
    if not isinstance(filename, str) or not filename.strip():
        raise UnsupportedWrite("104 personalCover video filename must be non-empty")
    if not isinstance(content_type, str) or not content_type.strip().lower().startswith("video/"):
        raise UnsupportedWrite("104 personalCover video content_type must start with video/")
    subtype = content_type.strip().lower().split("/", 1)[1].split(";", 1)[0].strip()
    ext = "mov" if subtype == "quicktime" else subtype
    if ext not in ALLOWED_VIDEO_EXTS:
        raise UnsupportedWrite("104 personalCover video type must be mp4, mov, or webm")
    return {
        "content": bytes(video_bytes),
        "filename": filename.strip(),
        "content_type": content_type.strip(),
        "ext": ext,
    }


def cover_video_body(file_id: str, *, ext: str) -> dict[str, Any]:
    if not isinstance(file_id, str) or not file_id.strip():
        raise UnsupportedWrite("104 personalCover video file_id must be non-empty")
    cleaned_ext = ext.strip().lower().lstrip(".") if isinstance(ext, str) else ""
    if cleaned_ext == "quicktime":
        cleaned_ext = "mov"
    if cleaned_ext not in ALLOWED_VIDEO_EXTS:
        raise UnsupportedWrite("104 personalCover video ext must be mp4, mov, or webm")
    return {
        "type": COVER_TYPE_VIDEO,
        "content": file_id.strip(),
        "ext": cleaned_ext,
    }


def is_info_cover_same_type_image_replacement(before: dict, action: str) -> bool:
    """True when set_image replaces an existing type=1 personalCover image."""
    if action != "set_image":
        return False
    try:
        current = native_info_cover(before)
    except UnsupportedWrite:
        return False
    return current.get("type") == COVER_TYPE_IMAGE


def verify_info_cover_write(
    before: dict,
    after: dict,
    *,
    expected_type: int,
    expected_url: str | None = None,
    expected_file_id: str | None = None,
) -> bool:
    """Verify personalCover matches expected state and no other field changed."""
    from .patch_verification import verify_untouched_blocks

    try:
        before_cover = native_info_cover(before)
        cover = native_info_cover(after)
    except UnsupportedWrite:
        return False
    if cover.get("type") != expected_type:
        return False
    if expected_type == COVER_TYPE_NONE:
        # Real 104 DELETE /profile/ajax/upload/coverImage returns fileId="background"
        # alongside type=0 and url="".
        if cover.get("url") not in ("", None) or cover.get("fileId") not in ("", None, "background"):
            return False
    elif expected_type == COVER_TYPE_IMAGE:
        url = cover.get("url")
        if not isinstance(url, str) or not url.strip():
            return False
        if (
            before_cover.get("type") == COVER_TYPE_IMAGE
            and cover == before_cover
            and before.get("resumeTimestamp") == after.get("resumeTimestamp")
        ):
            return False
    elif expected_type == COVER_TYPE_LINK:
        if cover.get("url") != expected_url:
            return False
    elif expected_type == COVER_TYPE_VIDEO:
        if cover.get("fileId") != expected_file_id:
            return False
    else:
        return False

    old_info = deepcopy(before.get("info"))
    new_info = deepcopy(after.get("info"))
    if not isinstance(old_info, dict) or not isinstance(new_info, dict):
        return False
    try:
        del old_info["formData"]["info"]["personalCover"]
        del new_info["formData"]["info"]["personalCover"]
    except (KeyError, TypeError):
        return False
    if old_info != new_info:
        return False
    return verify_untouched_blocks(before, after, changed="info")
