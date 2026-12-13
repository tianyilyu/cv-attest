"""Deterministic, unverified adapter drafts from compact form schemas."""

from __future__ import annotations

from typing import Any, Literal
from urllib.parse import urlsplit

from cv_attest.form_probe import probe_fingerprint
from cv_attest.models import ApplySpec, BasicInfoAdapterSpec, HazardRule, PortalAdapter, SelectorSpec


def generate_adapter_from_schema(
    portal_id: str,
    schema_dict: dict[str, Any],
    *,
    mode: Literal["sync", "apply"] = "sync",
) -> PortalAdapter:
    url = schema_dict["url"]
    if mode not in {"sync", "apply"} or schema_dict.get("mode", mode) != mode:
        raise ValueError("Probe mode differs from adapter mode. Check --mode before generating.")
    if not schema_dict.get("fields"):
        raise ValueError("Empty form probe. Inspect the loaded edit or application form again.")
    adapter = PortalAdapter(
        portal_id=portal_id, company=portal_id, site=urlsplit(url).netloc, entry_url=url,
        scope="maintenance_and_apply" if mode == "apply" else "resume_maintenance_only",
        adapter_status="unverified",
        form_fingerprint=probe_fingerprint(schema_dict),
        fingerprint_policy="warn" if mode == "apply" else "block",
    )
    basic: dict[str, SelectorSpec] = {}
    answers: dict[str, SelectorSpec] = {}
    attachment = None
    for field in schema_dict.get("fields", []):
        label = " ".join(str(field.get(key, "")) for key in (
            "label", "id", "name", "data_test", "data_form_field_id"
        )).lower().replace("-", "_")
        tag, kind = field.get("tag"), field.get("type")
        widget = "text_input"
        if kind == "file":
            widget = "file_upload"
        elif tag == "select" or field.get("role") == "combobox":
            widget = "select_dropdown"
        elif kind == "checkbox":
            widget = "checkbox"
        elif kind == "month":
            widget = "month_picker"
        elif kind == "date":
            widget = "date_input"
        elif tag == "textarea":
            widget = "textarea"
        spec = SelectorSpec(
            selector=field["candidate_selector"], widget=widget,
            required=bool(field.get("required")), max_chars=field.get("maxlength"),
            date_format="YYYY-MM-DD" if kind == "date" else "YYYY-MM",
        )
        key = None
        if kind == "file":
            if attachment is None:
                attachment = spec
                continue
        elif any(token in label for token in ("self_evaluation", "self evaluation", "自我评价", "补充")):
            key = "self_evaluation"
        elif any(token in label for token in ("skills", "技能")):
            key = "skills"
        elif any(token in label for token in ("email", "e_mail", "邮箱")):
            key = "email"
        elif any(token in label for token in ("mobile", "phone", "手机", "电话")):
            key = "mobile"
        elif any(token in label for token in ("full_name", "full name", "candidate_name", "candidate name", "姓名")) or field.get("name") == "name" or field.get("id") == "name":
            key = "name"
        elif mode == "apply" and any(token in label for token in ("start_date", "start date", "到岗", "入职")):
            key = "earliest_start_date"
        elif mode == "apply" and any(token in label for token in ("city", "城市")):
            key = "preferred_city"
        if key in {"self_evaluation", "skills"} and mode == "sync" and getattr(adapter, key) is None:
            setattr(adapter, key, spec)
            continue
        if key in {"name", "email", "mobile"} and mode == "sync" and key not in basic:
            basic[key] = spec
            continue
        if mode == "apply" and key and key not in answers:
            answers[key] = spec
            continue
        adapter.observed_notes.append(f"Unmapped field: {field.get('label') or field.get('name') or field['candidate_selector']} ({field['candidate_selector']}).")
    submit = None
    for button in schema_dict.get("buttons", []):
        text = button.get("text", "").lower()
        selector = button["candidate_selector"]
        if button.get("is_hazard_candidate") or any(word in text for word in ("解析", "覆盖", "parse", "overwrite")):
            adapter.hazards.append(HazardRule(selector=selector, reason="DOM probe identified parse/overwrite control."))
        elif mode == "sync" and any(word in text for word in ("save", "保存", "提交简历")):
            if adapter.save_button is None:
                adapter.save_button = SelectorSpec(selector=selector)
        elif mode == "apply" and any(word in text for word in ("submit", "apply", "提交", "投递")):
            if submit is None:
                submit = SelectorSpec(selector=selector)
    if mode == "apply":
        adapter.apply = ApplySpec(attachment=attachment, answers=answers, submit_button=submit)
        adapter.observed_notes.append("Verify selectors and receipt_selector; explicitly enable application_actions_enabled before apply.")
    else:
        adapter.attachment = attachment
        adapter.basic_info = BasicInfoAdapterSpec(**basic) if basic else None
        adapter.profile_edit_url = url
    adapter.observed_notes.append("Generated from a structural probe; verify routes and persisted readback before upgrading adapter_status.")
    return adapter
