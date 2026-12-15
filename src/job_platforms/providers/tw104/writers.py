"""Section-level 104 resume serializers derived from the frontend.

Every supported block has its own encoder, allowed JSON Patch paths, and
snapshot extractor for exact read-after-write verification. Unknown sections,
nested operations, or data shapes are rejected before any network write.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from job_platforms.core.errors import UnsupportedWrite
from .info_fields import (
    INFO_PATHS,
    native_info_data,
    info_verification_data,
    info_request_body,
)
from .job_condition import (
    EDITABLE_PATHS as JOB_CONDITION_PATHS,
    native_job_condition,
    job_condition_verification_data,
    job_condition_request_body,
)


BIO_PATHS = frozenset((
    "/bio/formData/bio/chi",
    "/bio/formData/bio/eng",
))
CERTIFICATE_PATHS = frozenset((
    "/certificate/formData/certificate/certificates",
    "/certificate/formData/certificate/others",
))
SIDEBAR_PATHS = frozenset(("/sidebar",))
EXPERIENCE_SENIORITY_PATHS = frozenset((
    "/experience/formData/seniority/value",
))
WRITE_PATH_TO_SECTION = {
    **{path: "info" for path in INFO_PATHS},
    **{path: "bio" for path in BIO_PATHS},
    **{path: "certificate" for path in CERTIFICATE_PATHS},
    **{path: "sidebar" for path in SIDEBAR_PATHS},
    **{path: "jobCondition" for path in JOB_CONDITION_PATHS},
    **{path: "experience" for path in EXPERIENCE_SENIORITY_PATHS},
}


def bio_data(document: dict[str, Any]) -> dict[str, str]:
    try:
        value = document["bio"]["formData"]["bio"]
        chi, eng = value["chi"], value["eng"]
    except (KeyError, TypeError) as exc:
        raise UnsupportedWrite("104 BIO response shape is not supported") from exc
    if not isinstance(chi, str) or not isinstance(eng, str):
        raise UnsupportedWrite("104 BIO expects string values for both languages")
    return {"chi": chi, "eng": eng}


def certificate_data(document: dict[str, Any]) -> dict[str, Any]:
    try:
        value = document["certificate"]["formData"]["certificate"]
        others = value["others"]
    except (KeyError, TypeError) as exc:
        raise UnsupportedWrite("104 CERTIFICATE response shape is not supported") from exc
    if not isinstance(value, dict) or not isinstance(others, str):
        raise UnsupportedWrite("104 CERTIFICATE expects a native object and text")
    if "certificates" in value:
        certificates = value["certificates"]
        if (
            not isinstance(certificates, list)
            or not all(isinstance(item, dict) for item in certificates)
        ):
            raise UnsupportedWrite("104 CERTIFICATE invalid linked certificates")
    elif value.get("certifications") == []:
        # Live GET on an initialized but link-free certificate section
        # has {certifications:[],others:...} and no certificates key.
        certificates = []
    else:
        raise UnsupportedWrite(
            "104 CERTIFICATE associations cannot be inferred from this response"
        )
    if "certifications" in value and (
        not isinstance(value["certifications"], list)
        or (value["certifications"] and "certificates" not in value)
    ):
        raise UnsupportedWrite("104 CERTIFICATE has unsupported linked records")
    return {"certificates": deepcopy(certificates), "others": others}


def sidebar_records(document: dict[str, Any]) -> list[dict[str, Any]]:
    """Source-observed sidebar array with unique, unambiguous entry identifiers."""
    records = document.get("sidebar")
    if not isinstance(records, list):
        raise UnsupportedWrite("104 SIDEBAR is not an array")
    ids = []
    for record in records:
        if not isinstance(record, dict):
            raise UnsupportedWrite("104 SIDEBAR contains a non-object entry")
        identifier = record.get("id")
        if (not isinstance(identifier, (str, int)) or
                isinstance(identifier, bool) or
                isinstance(identifier, str) and not identifier):
            raise UnsupportedWrite("104 SIDEBAR entry has no valid identifier")
        ids.append(identifier)
    # Keep number and string IDs distinct while disallowing duplicates.
    if len(set((type(x).__name__, x) for x in ids)) != len(ids):
        raise UnsupportedWrite("104 SIDEBAR contains duplicate identifiers")
    return deepcopy(records)


def sidebar_data(document: dict[str, Any]) -> dict[str, Any]:
    return {"ids": [item["id"] for item in sidebar_records(document)]}


def validate_section_edit(before: dict, after: dict, section: str) -> None:
    """Prohibit unintended changes to metadata that the upstream PUT discards."""
    if section != "sidebar":
        return
    old = sidebar_records(before)
    new = sidebar_records(after)
    if len(old) != len(new):
        raise UnsupportedWrite("SIDEBAR reorder cannot add or remove records")
    def by_id(records: list[dict]) -> dict[tuple[str, str | int], dict]:
        return {(type(item["id"]).__name__, item["id"]): item for item in records}
    if by_id(old) != by_id(new):
        raise UnsupportedWrite(
            "SIDEBAR only supports reordering existing records; no metadata edits"
        )


def experience_seniority_data(document: dict[str, Any]) -> dict[str, Any]:
    """Project the single-field 104 experience seniority PUT contract.

    The UI sends only the selected seniority value, not the experiences list.
    This projection verifies the value without comparing derived display text.
    """
    try:
        seniority = document["experience"]["formData"]["seniority"]
        value = seniority["value"]
    except (KeyError, TypeError) as exc:
        raise UnsupportedWrite(
            "104 EXPERIENCE seniority response shape is not supported"
        ) from exc
    if isinstance(value, bool) or value is not None and not isinstance(value, (int, str)):
        raise UnsupportedWrite("104 EXPERIENCE seniority must be numeric/string/null")
    return {"value": value}


def section_data(document: dict[str, Any], section: str) -> dict[str, Any]:
    if section == "info":
        return info_verification_data(document)
    if section == "bio":
        return bio_data(document)
    if section == "certificate":
        return certificate_data(document)
    if section == "sidebar":
        return sidebar_data(document)
    if section == "jobCondition":
        return job_condition_verification_data(document)
    if section == "experience":
        return experience_seniority_data(document)
    raise UnsupportedWrite("No verified serializer for this 104 section")


def section_request_body(document: dict[str, Any], section: str) -> dict:
    """Preserve unaffected sibling values inside the same section."""
    if section == "info":
        return info_request_body(document)
    if section == "jobCondition":
        return job_condition_request_body(document)
    if section == "experience":
        value = experience_seniority_data(document)["value"]
        if value is None or value == "":
            raise UnsupportedWrite("104 EXPERIENCE seniority write needs a selected value")
        return {"blockValueList": {"experience": {"seniority": value}}}
    return {"blockValueList": {section: (
        {"bio": bio_data(document)} if section == "bio"
        else certificate_data(document) if section == "certificate"
        else [{"id": item["id"]} for item in sidebar_records(document)]
             if section == "sidebar"
        else _unsupported()
    )}}


def _unsupported():
    raise UnsupportedWrite("No 104 request body encoder for this section")


def bio_request_body(document: dict[str, Any]) -> dict:
    """Backward-compatible BIO serializer alias."""
    return section_request_body(document, "bio")


def patch_path_catalog() -> dict[str, Any]:
    """Describe exactly the currently mapped JSON Patch REPLACE targets.

    Site GET schemas contain many read-only identity, media and record-list
    fields. Exposing the narrow local write whitelist lets API consumers
    choose a supported path before attempting a plan. This is not proof of
    successful upstream submission: real write verification varies by field.
    Native record CRUD, themes and uploads use separate explicit methods.
    """
    grouped: dict[str, list[str]] = {}
    for path, section in sorted(WRITE_PATH_TO_SECTION.items()):
        grouped.setdefault(section, []).append(path)
    return {
        "provider": "tw104",
        "operation": "replace",
        "sections": grouped,
        "test_preconditions": "Allowed on readable existing JSON Pointer paths",
        "native_record_crud": "Separate SDK/CLI/HTTP methods",
        "scope": "source-mapped only; current 104 site acceptance not guaranteed",
        "atomic": False,
        "persisted": False,
    }


def checked_write_paths(operations: list) -> list[str]:
    """Only strict complete-field replacement is currently supported."""
    paths = []
    for operation in operations:
        if operation.op == "test":
            continue
        if operation.op != "replace" or operation.path not in WRITE_PATH_TO_SECTION:
            raise UnsupportedWrite(
                "This field or JSON Patch operation has not been mapped "
                "to an upstream 104 write request"
            )
        paths.append(operation.path)
    return list(dict.fromkeys(paths))


def changed_sections(paths: list[str]) -> list[str]:
    """Order sections by their first modified field, not by name."""
    return list(dict.fromkeys(WRITE_PATH_TO_SECTION[path] for path in paths))
