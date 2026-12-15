"""Non-transactional 104 JSON Patch read-after-write preservation checks.

A target value being correct does not establish that its parent record or
other resume sections survived a PUT. The only known stable-GET exception
is the four rotating opaque access fields on PORTFOLIO FILE attachments.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from job_platforms.core.errors import UnsupportedWrite
from .layout_theme import _same_portfolio_ignoring_file_access_tokens
from .writers import section_data, sidebar_records

# These are the source-observed editable native blocks in a resumeByBlock GET.
# Snapshot comparison is strict for all but rotating signed media access tokens
# on PORTFOLIO FILE, PROJECT image/video, and CUSTOM image attachments.
PRESERVE_BLOCKS = (
    "info", "education", "experience", "jobCondition", "skill",
    "certificate", "language", "project", "portfolio", "bio",
    "referrer", "sidebar", "under18", "custom",
    *(f"custom{i}" for i in range(1, 7)),
)


def _normalize_rotating_custom_block(block: Any) -> Any:
    """Mask only rotating 104 signed tokens on type=1 CUSTOM images; keep LINK strict."""
    if not isinstance(block, dict):
        return block
    copy = deepcopy(block)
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


def normalize_rotating_project_row(row: Any) -> Any:
    """Mask only rotating 104 signed tokens on type=1/2 PROJECT media; keep LINK strict."""
    if not isinstance(row, dict):
        return row
    copy = deepcopy(row)
    img = copy.get("img")
    if isinstance(img, dict) and img.get("type") in (1, 2):
        if isinstance(img.get("fileId"), str) and img["fileId"].startswith("$$:v1:"):
            img["fileId"] = "<rotating-token>"
        if isinstance(img.get("url"), str) and (
            img["url"].startswith("/profile/images/") or img["url"].startswith("https://")
        ):
            img["url"] = "<rotating-url>"
        if isinstance(img.get("thumbnailUrl"), str) and img["thumbnailUrl"]:
            img["thumbnailUrl"] = "<rotating-thumb>"
    return copy


def _normalize_rotating_project_block(block: Any) -> Any:
    """Mask only rotating 104 signed tokens on type=1/2 PROJECT media; keep LINK strict."""
    if not isinstance(block, dict):
        return block
    copy = deepcopy(block)
    form = copy.get("formData")
    if not isinstance(form, dict) or not isinstance(form.get("projects"), list):
        return copy
    form["projects"] = [normalize_rotating_project_row(row) for row in form["projects"]]
    return copy


def stable_block_equal(before: dict, after: dict, block: str) -> bool:
    """Compare an entire non-target section, with proven rotating-token cases."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        return False
    if (block in before) != (block in after):
        return False
    if block not in before:
        return True
    if before[block] == after[block]:
        return True
    if block == "portfolio":
        return _same_portfolio_ignoring_file_access_tokens(
            before[block], after[block],
        )
    if block in {f"custom{i}" for i in range(1, 7)}:
        return (
            _normalize_rotating_custom_block(before[block])
            == _normalize_rotating_custom_block(after[block])
        )
    if block == "project":
        return (
            _normalize_rotating_project_block(before[block])
            == _normalize_rotating_project_block(after[block])
        )
    return False


def verify_optional_block_sidebar_transition(
    before: dict, after: dict, section: str,
) -> bool:
    """Protect sidebar while allowing 104's exact block activation toggle.

    Real 104 appends ``{"id": section}`` to ``sidebar`` when an optional empty
    block (e.g. ``certificate``, ``project``) becomes populated, and removes it
    when the block collapses back to ``{}``. Any other sidebar mutation fails.
    """
    if ("sidebar" in before) != ("sidebar" in after):
        return False
    if "sidebar" not in before:
        return True
    old = before["sidebar"]
    new = after["sidebar"]
    if old == new:
        return True
    if not isinstance(old, list) or not isinstance(new, list):
        return False
    before_empty = section not in before or before.get(section, {}).get("formData") == {}
    after_empty = section not in after or after.get(section, {}).get("formData") == {}
    if before_empty and not after_empty:
        already = any(isinstance(r, dict) and r.get("id") == section for r in old)
        return (not already) and new == [*old, {"id": section}]
    if not before_empty and after_empty:
        return new == [
            r for r in old if not (isinstance(r, dict) and r.get("id") == section)
        ]
    return False


def verify_untouched_blocks(
    before: dict, after: dict, *, changed: str | tuple[str, ...],
) -> bool:
    """Ensure a native action never silently corrupts other known blocks.

    Native record CRUD/layout/sort/upload are single-block operations, but
    unlike PATCH their success checks previously inspected only the target.
    An aggregate `custom` theme selection is also valid although most
    CUSTOM editor records use dynamic custom1..6 keys; the latter stay
    protected as separate blocks. Reuse the exact same FILE-only
    rotating access-token exemption as PATCH;
    all LINK URLs and all other section data remain strict.

    This compares a before/after GET *after* a submitted remote action; it
    does not provide upstream transactions, rollback or server-side CAS.
    """
    if not isinstance(before, dict) or not isinstance(after, dict):
        return False
    allowed = (changed,) if type(changed) is str else changed
    if not isinstance(allowed, tuple) or not allowed or any(
        type(block) is not str or block not in (*PRESERVE_BLOCKS, "custom")
        for block in allowed
    ) or len(allowed) != len(set(allowed)):
        return False
    try:
        return all(
            stable_block_equal(before, after, block)
            for block in PRESERVE_BLOCKS if block not in allowed
        )
    except (UnsupportedWrite, ValueError, TypeError, KeyError, AttributeError):
        return False


def _strip_target_data(document: dict[str, Any], section: str) -> dict:
    """Remove only fields whose change was verified by section_data()."""
    native = deepcopy(document[section])
    form = native["formData"]
    if section == "experience":
        # Seniority PUT changes its label along with its numeric value.
        # Keep *all* experiences and all other form/section metadata intact.
        del form["seniority"]
    elif section == "bio":
        # section_data verifies BOTH chi and eng, even for a one-field PATCH.
        del form["bio"]
    elif section == "certificate":
        cert = form["certificate"]
        del cert["others"]
        # Native GET may use `certifications` with no `certificates` key.
        # The latter is a writer field; the former must not change unnoticed.
        cert.pop("certificates", None)
    else:
        raise UnsupportedWrite("No partial-section verification for this writer")
    return native


def _same_sidebar_records(before: dict, after: dict) -> bool:
    old = sidebar_records(before)
    new = sidebar_records(after)
    if len(old) != len(new):
        return False
    def map_by_id(rows):
        return {(type(row["id"]).__name__, row["id"]): row for row in rows}
    return map_by_id(old) == map_by_id(new)


def verify_patch_transition(
    before: dict, after: dict, section: str, desired_section: Any,
) -> bool:
    """Require the expected write *and* preservation of unmodified data.

    Compare against the newest pre-PUT GET, not the initial edit-plan GET,
    because earlier verified blocks in a multi-section save intentionally
    changed. Never make a retry decision from a failed/ambiguous check.
    """
    if section not in PRESERVE_BLOCKS or not isinstance(after, dict):
        return False
    try:
        if section_data(after, section) != desired_section:
            return False
        if not verify_untouched_blocks(before, after, changed=section):
            return False
        if section == "sidebar":
            return _same_sidebar_records(before, after)
        if section in ("bio", "certificate", "experience"):
            return _strip_target_data(before, section) == _strip_target_data(after, section)
        # INFO and JOB_CONDITION section_data already include all known
        # editable native form fields and theme data. Their serializer read-
        # back contract is deliberately not broadened to volatile view props.
        return True
    except (UnsupportedWrite, KeyError, TypeError, ValueError, AttributeError):
        return False
