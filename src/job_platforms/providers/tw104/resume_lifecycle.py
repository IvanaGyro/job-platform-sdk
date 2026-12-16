"""104 whole-resume lifecycle helpers: rename, duplicate, and delete.

Source-mapped from deployed 104 overview/editor bundles (2026-12-16):
- Rename: POST /profile/ajax/renameResume?vno=<vno> with {"resumeName": title}
- Duplicate: POST /profile/ajax/createResume with
  {"resumeName": title, "resumeType": 1, "insertType": source_vno}
- Delete: DELETE /profile/ajax/deleteResume?vno=<vno>

Validation follows live GET /profile/ajax/inputField (`resume.name.maxLength`,
`resume.name.regex`, `resume.count`) plus the editor's `regexSlash` rule.
"""
from __future__ import annotations

import re
from typing import Any

from job_platforms.core.errors import UnsupportedWrite

DEFAULT_MAX_NAME_LENGTH = 50
DEFAULT_MAX_RESUMES = 7
# Live fallback matching inputField.resume.name.regex (2026-12-16).
DEFAULT_NAME_REGEX = (
    r"""^[^`><;#@\!”‘?~%*^${}=<>\\|‵＜＞；＃＠！“？～％＄＊︿｛｝＝＼'"＂]+$"""
)


def resume_name_rules(input_fields: dict | None) -> tuple[int, str]:
    """Extract (max_length, regex) from live inputField.resume.name."""
    if not isinstance(input_fields, dict):
        return DEFAULT_MAX_NAME_LENGTH, DEFAULT_NAME_REGEX
    resume_cfg = input_fields.get("resume")
    if not isinstance(resume_cfg, dict):
        return DEFAULT_MAX_NAME_LENGTH, DEFAULT_NAME_REGEX
    name_cfg = resume_cfg.get("name")
    if not isinstance(name_cfg, dict):
        return DEFAULT_MAX_NAME_LENGTH, DEFAULT_NAME_REGEX
    max_len = name_cfg.get("maxLength", DEFAULT_MAX_NAME_LENGTH)
    pattern = name_cfg.get("regex", DEFAULT_NAME_REGEX)
    if type(max_len) is not int or max_len < 1:
        raise UnsupportedWrite("104 resume name maxLength unavailable")
    if not isinstance(pattern, str) or not pattern:
        raise UnsupportedWrite("104 resume name regex unavailable")
    return max_len, pattern


def resume_capacity_limit(input_fields: dict | None) -> int:
    """Extract max resume count from live inputField.resume.count."""
    if not isinstance(input_fields, dict):
        return DEFAULT_MAX_RESUMES
    resume_cfg = input_fields.get("resume")
    if not isinstance(resume_cfg, dict):
        return DEFAULT_MAX_RESUMES
    count = resume_cfg.get("count", DEFAULT_MAX_RESUMES)
    if type(count) is not int or count < 1:
        raise UnsupportedWrite("104 resume capacity unavailable")
    return count


def validate_resume_name(
    title: Any, *, input_fields: dict | None = None,
) -> str:
    """Validate a 104 resume title against official editor constraints."""
    if not isinstance(title, str):
        raise UnsupportedWrite("104 resume title must be a string")
    cleaned = title.strip()
    if not cleaned or cleaned != title:
        raise UnsupportedWrite(
            "104 resume title must be non-empty without leading/trailing whitespace"
        )
    max_len, pattern = resume_name_rules(input_fields)
    if len(cleaned) > max_len:
        raise UnsupportedWrite(f"104 resume title exceeds {max_len} characters")
    if "/" in cleaned:
        raise UnsupportedWrite("104 resume title cannot contain '/'")
    try:
        matched = re.fullmatch(pattern, cleaned) is not None
    except re.error as exc:
        raise UnsupportedWrite("104 resume title regex invalid") from exc
    if not matched:
        raise UnsupportedWrite("104 resume title contains unsupported characters")
    return cleaned


def rename_resume_body(
    title: Any, *, input_fields: dict | None = None,
) -> dict:
    """Build native POST /profile/ajax/renameResume body."""
    return {"resumeName": validate_resume_name(title, input_fields=input_fields)}


def duplicate_resume_body(
    source_version: str,
    *,
    title: Any,
    resume_type: int = 1,
    input_fields: dict | None = None,
) -> dict:
    """Build native POST /profile/ajax/createResume copy body."""
    if not isinstance(source_version, str) or not source_version.strip():
        raise UnsupportedWrite("104 source resume version is required")
    if type(resume_type) is not int or resume_type not in (1, 2):
        raise UnsupportedWrite("104 resume_type must be 1 (normal) or 2 (campus/intern)")
    return {
        "resumeName": validate_resume_name(title, input_fields=input_fields),
        "resumeType": resume_type,
        "insertType": source_version.strip(),
    }


def _overview_by_version(overview: Any) -> dict[str, dict]:
    if not isinstance(overview, list):
        raise UnsupportedWrite("104 resume overview must be a list")
    mapping: dict[str, dict] = {}
    for item in overview:
        if not isinstance(item, dict) or not item.get("versionNo"):
            raise UnsupportedWrite("104 resume overview item missing versionNo")
        mapping[str(item["versionNo"])] = item
    return mapping


def verify_resume_renamed(
    before_overview: list[dict],
    after_overview: list[dict],
    *,
    version: str,
    title: str,
) -> bool:
    """Verify exact rename of one resume while keeping all other resumes intact."""
    try:
        before = _overview_by_version(before_overview)
        after = _overview_by_version(after_overview)
    except UnsupportedWrite:
        return False
    if version not in before or set(before) != set(after):
        return False
    if after[version].get("title") != title:
        return False
    return all(
        before[v].get("title") == after[v].get("title")
        for v in before if v != version
    )


def verify_resume_duplicated(
    before_overview: list[dict],
    after_overview: list[dict],
    *,
    new_version: str,
    title: str,
) -> bool:
    """Verify one new resume appeared with expected title and siblings intact."""
    try:
        before = _overview_by_version(before_overview)
        after = _overview_by_version(after_overview)
    except UnsupportedWrite:
        return False
    if new_version in before or set(after) != set(before) | {new_version}:
        return False
    # Live 104 appends " (複製)" to copied resume titles server-side.
    if after[new_version].get("title") not in (title, f"{title} (複製)"):
        return False
    return all(
        before[v].get("title") == after[v].get("title")
        for v in before
    )


def verify_resume_deleted(
    before_overview: list[dict],
    after_overview: list[dict],
    *,
    version: str,
) -> bool:
    """Verify exact deletion of one resume while all other resumes survive."""
    try:
        before = _overview_by_version(before_overview)
        after = _overview_by_version(after_overview)
    except UnsupportedWrite:
        return False
    if version not in before or set(after) != set(before) - {version}:
        return False
    return all(
        before[v].get("title") == after[v].get("title")
        for v in after
    )
