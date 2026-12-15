"""104 certificate-association writer via official PDA BFF REST endpoints.

Deployed frontend module 779c / api.certificationConnect maps to:
  GET    /api/certifications                             (account-owned list)
  PUT    /api/user-resumes/{vno}/certifications          ({"certIds": [...]})
  DELETE /api/user-resumes/{vno}/certifications/{id}

No global certificate record is created, edited or deleted by this writer.
Works over both BrowserTransport and CurlCffiTransport.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from job_platforms.core.errors import UnsupportedWrite, VerificationError

from .certificate_connection_contract import (
    _id, certificate_connect_plan, certificate_disconnect_plan,
)

# Official certificate editor UI importLimit=20 (module 779c component).
MAX_IMPORT = 20


def linked_certificate_items(
    document: dict,
) -> dict[int | str, tuple[int | str, dict]]:
    """Read grouped, resume-owned items, retaining stable existing metadata.

    Real 104 returns ``certificate.formData == {}`` when a resume has no linked
    certificates and no ``others`` text; treat that empty block as 0 items.
    """
    try:
        form_data = document["certificate"]["formData"]
    except (KeyError, TypeError):
        raise UnsupportedWrite("104 linked certificate native GET unavailable") from None
    if not isinstance(form_data, dict):
        raise UnsupportedWrite("104 linked certificate native GET unavailable")
    if form_data == {}:
        return {}
    value = form_data.get("certificate")
    if not isinstance(value, dict):
        raise UnsupportedWrite("104 linked certificate native GET unavailable")
    groups = value.get("certifications")
    if not isinstance(groups, list):
        raise UnsupportedWrite("104 linked certificate groups are missing")
    if not isinstance(value.get("others"), str):
        raise UnsupportedWrite("104 linked certificate text metadata missing")
    entries: dict[int | str, tuple[int | str, dict]] = {}
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("items"), list):
            raise UnsupportedWrite("104 linked certificate grouping changed")
        if not isinstance(group.get("category"), (int, str)):
            raise UnsupportedWrite("104 linked certificate group category missing")
        for item in group["items"]:
            if not isinstance(item, dict):
                raise UnsupportedWrite("104 linked certificate record must be an object")
            entry = _id(item.get("id"))
            if entry in entries:
                raise UnsupportedWrite("104 linked certificate IDs are ambiguous")
            entries[entry] = (group["category"], deepcopy(item))
    return entries


def linked_certificate_ids(document: dict) -> frozenset[int | str]:
    return frozenset(linked_certificate_items(document))


def _others_text(document: dict) -> str:
    form_data = document["certificate"]["formData"]
    if form_data == {}:
        return ""
    return form_data["certificate"]["others"]


def verify_certificate_association(
    before: dict, after: dict, *,
    desired_ids: frozenset[int | str],
) -> bool:
    """No certificate text/layout/other section may be silently replaced."""
    prior_items = linked_certificate_items(before)
    next_items = linked_certificate_items(after)
    if frozenset(next_items) != desired_ids:
        return False
    # Existing account-owned certificates must retain their metadata, not
    # silently mutate when the resume-level relationship changes.
    if any(next_items.get(cert_id) != old for cert_id, old in prior_items.items()
           if cert_id in next_items):
        return False
    before_fd = before["certificate"]["formData"]
    after_fd = after["certificate"]["formData"]
    if before_fd == {}:
        # Connecting from an empty block initializes themeChoose and others="".
        if desired_ids:
            return _others_text(after) == ""
        return after_fd == {}
    if not desired_ids and _others_text(before) == "" and after_fd == {}:
        # Real 104 auto-collapses the block to {} after removing the last link
        # when others is empty.
        return True
    if after_fd == {}:
        return False
    previous = deepcopy(before["certificate"])
    latest = deepcopy(after["certificate"])
    for obj in (previous, latest):
        del obj["formData"]["certificate"]["certifications"]
    return previous == latest


def verify_certificate_sidebar_transition(before: dict, after: dict) -> bool:
    """Protect sidebar while allowing 104's exact certificate activation toggle.

    Real 104 appends ``{"id": "certificate"}`` to ``sidebar`` when an empty
    certificate block becomes populated and removes it when the block collapses
    back to ``{}``. Any other sidebar mutation fails closed.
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
    before_empty = before.get("certificate", {}).get("formData") == {}
    after_empty = after.get("certificate", {}).get("formData") == {}
    if before_empty and not after_empty:
        already = any(isinstance(r, dict) and r.get("id") == "certificate" for r in old)
        return (not already) and new == [*old, {"id": "certificate"}]
    if not before_empty and after_empty:
        return new == [
            r for r in old if not (isinstance(r, dict) and r.get("id") == "certificate")
        ]
    return False


async def fetch_account_certification_ids(transport: Any) -> frozenset[int | str]:
    """Fetch account-owned certificate IDs from GET /api/certifications."""
    payload = await transport.get_json("/api/certifications")
    records = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(records, list):
        raise UnsupportedWrite("Account certificate option list shape changed")
    owned: set[int | str] = set()
    for record in records:
        if not isinstance(record, dict):
            raise UnsupportedWrite("Account certificate option record must be an object")
        owned.add(_id(record.get("id")))
    return frozenset(owned)


async def dispatch_certification_action(
    transport: Any, *, resume_id: str, action: str,
    ids: list[int | str], record_id: int | str | None,
) -> None:
    """Submit one authenticated official 104 certification association request."""
    if action == "connect":
        owned = await fetch_account_certification_ids(transport)
        if not all(cert_id in owned for cert_id in ids):
            raise UnsupportedWrite(
                "Selected certificate ID is not in account-owned list"
            )
        await transport.request(
            "PUT",
            f"/api/user-resumes/{resume_id}/certifications",
            json_data={"certIds": list(ids)},
        )
        return
    if action == "disconnect":
        await transport.request(
            "DELETE",
            f"/api/user-resumes/{resume_id}/certifications/{record_id}",
        )
        return
    raise UnsupportedWrite("104 certificate association action unsupported")


def validate_certificate_action(
    before: dict, *, action: str,
    ids: Any = None, record_id: Any = None,
) -> frozenset[int | str]:
    existing = linked_certificate_ids(before)
    if action == "connect":
        if record_id is not None:
            raise UnsupportedWrite("104 certificate connect accepts no record ID")
        certificate_connect_plan(ids)
        if len(ids) > MAX_IMPORT:
            raise UnsupportedWrite("104 certificate import exceeds editor limit 20")
        desired = frozenset(ids)
        if desired == existing:
            raise UnsupportedWrite("104 certificate selection unchanged")
        return desired
    if action == "disconnect":
        if ids is not None:
            raise UnsupportedWrite("104 certificate disconnect accepts no selection list")
        valid_id = certificate_disconnect_plan(record_id)["record_id"]
        if valid_id not in existing:
            raise UnsupportedWrite("104 certificate is not linked to this resume")
        return existing - {valid_id}
    raise UnsupportedWrite("104 certificate association action unsupported")
