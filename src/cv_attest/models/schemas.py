"""Core Pydantic schemas for cv-attest."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ContactInfo(BaseModel):
    name: str
    mobile: str
    email: str
    wechat: str | None = None


class EducationEntry(BaseModel):
    school: str
    faculty: str | None = None
    major: str
    degree: str
    status: str
    start_month: str
    end_month: str
    end_is_expected: bool = False
    highlights: str | None = None
    forbidden_phrases: list[str] = Field(default_factory=list)


class ProjectEntry(BaseModel):
    id: str
    name: str
    role: str | None = None
    start_month: str
    end_month: str
    default_variant: str = "compact"
    variants: dict[str, str] = Field(default_factory=dict)
    forbidden_phrases: list[str] = Field(default_factory=list)


class EmploymentEntry(BaseModel):
    id: str
    company: str
    department: str | None = None
    title: str
    start_month: str
    end_month: str
    exact_start_date: str | None = None
    exact_end_date: str | None = None
    is_current: bool = False
    default_variant: str = "compact"
    variants: dict[str, str] = Field(default_factory=dict)
    forbidden_phrases: list[str] = Field(default_factory=list)


class GuardrailConfig(BaseModel):
    global_forbidden_phrases: list[str] = Field(default_factory=list)
    allowed_extra_numbers: list[str] = Field(default_factory=list)
    numeric_equivalents: dict[str, list[str]] = Field(default_factory=dict)
    enforce_tex_grounding: bool = True


class ResumeSourceConfig(BaseModel):
    checked_on: str
    authoritative_directory: str | None = None
    pdf_path: str
    tex_path: str | None = None
    sha256: str
    tex_sha256: str | None = None
    size_bytes: int | None = None
    pages: int | None = None
    role_focus: str | None = None
    source_version: str | None = None


class FactsConfig(BaseModel):
    contact: ContactInfo
    education: list[EducationEntry]
    employment: list[EmploymentEntry]
    projects: list[ProjectEntry] = Field(default_factory=list)
    summary_variants: dict[str, str] = Field(default_factory=dict)
    skills: str = ""
    unknown_fields_do_not_invent: list[str] = Field(default_factory=list)
    guardrails: GuardrailConfig = Field(default_factory=GuardrailConfig)


class AttachmentInfo(BaseModel):
    path: str
    sha256: str
    pages: int
    bytes: int


class PortalEmploymentPacket(BaseModel):
    id: str
    company: str
    department: str | None = None
    title: str
    start_month: str
    end_month: str
    exact_start_date: str | None = None
    exact_end_date: str | None = None
    is_current: bool = False
    description: str
    description_characters: int
    variants: dict[str, str] = Field(default_factory=dict)


class PortalProjectPacket(ProjectEntry):
    description: str
    description_characters: int


class PortalPacket(BaseModel):
    schema_version: str = "2.0"
    derived_on: str
    source_sha256: str
    tex_sha256: str | None = None
    source_pdf: str
    source_tex: str | None = None
    authority_note: str
    contact: ContactInfo
    education: list[EducationEntry]
    employment: list[PortalEmploymentPacket]
    projects: list[PortalProjectPacket] = Field(default_factory=list)
    summary_variants: dict[str, str]
    skills: str
    attachment: AttachmentInfo
    unknown_fields_do_not_invent: list[str] = Field(default_factory=list)
    operation_scope: str = "官网个人简历维护；不提交岗位申请"


class SelectorSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    selector: str
    widget: Literal[
        "text_input",
        "textarea",
        "react_controlled",
        "month_picker",
        "date_input",
        "select_dropdown",
        "checkbox",
        "file_upload",
    ] = "text_input"
    max_chars: int | None = Field(default=None, ge=0)
    end_selector: str | None = None
    clear_before_fill: bool = True
    required: bool = False
    date_format: Literal["YYYY-MM", "YYYY-MM-DD"] = "YYYY-MM"
    notes: str | None = None


class BasicInfoAdapterSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: SelectorSpec | None = None
    email: SelectorSpec | None = None
    mobile: SelectorSpec | None = None


class EmploymentAdapterSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    list_selector: str
    item_selector: str | None = None
    title: SelectorSpec
    company: SelectorSpec | None = None
    start_month: SelectorSpec | None = None
    end_month: SelectorSpec | None = None
    date_group_selector: str | None = None
    description: SelectorSpec
    variant_map: dict[str, str] = Field(default_factory=dict)


class EducationAdapterSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    list_selector: str
    item_selector: str | None = None
    school: SelectorSpec | None = None
    faculty: SelectorSpec | None = None
    major: SelectorSpec | None = None
    degree: SelectorSpec | None = None
    start_month: SelectorSpec | None = None
    end_month: SelectorSpec | None = None
    date_group_selector: str | None = None
    highlights: SelectorSpec | None = None


class ProjectAdapterSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    list_selector: str
    item_selector: str | None = None
    name: SelectorSpec | None = None
    role: SelectorSpec | None = None
    start_month: SelectorSpec | None = None
    end_month: SelectorSpec | None = None
    date_group_selector: str | None = None
    description: SelectorSpec | None = None
    variant_map: dict[str, str] = Field(default_factory=dict)


class HazardRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    selector: str
    action: Literal["never_click", "warn"] = "never_click"
    reason: str


class ReadbackFieldSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    selector: str
    expected_from: str
    route: Literal["view", "edit"] = "view"
    value_source: Literal["inner_text", "input_value"] = "inner_text"
    match_mode: Literal["exact", "contains", "regex_nonempty", "timestamp_after", "count_at_least"] = "contains"


class PortalRules(BaseModel):
    model_config = ConfigDict(extra="forbid")

    single_active_application_lock: bool | None = None
    profile_shared_scope: str = "unverified"
    attachment_overwrites_history: str = "unverified"
    notes: list[str] = Field(default_factory=list)


class ApplySpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attachment: SelectorSpec | None = None
    answers: dict[str, SelectorSpec] = Field(default_factory=dict)
    submit_button: SelectorSpec | None = None
    receipt_selector: str | None = None


class PortalAdapter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    portal_id: str
    company: str
    ats_family: Literal["feishu_atsx", "mokahr", "tencent_join", "custom"] = "custom"
    site: str
    entry_url: str
    profile_view_url: str | None = None
    profile_edit_url: str | None = None
    scope: Literal["resume_maintenance_only", "read_only", "maintenance_and_apply"] = (
        "resume_maintenance_only"
    )
    application_actions_enabled: bool = False
    verified_on: str | None = None
    adapter_status: Literal["unverified", "selectors_verified", "readback_verified"] = "unverified"
    form_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    fingerprint_policy: Literal["auto", "block", "warn"] = "auto"
    attachment: SelectorSpec | None = None
    upload_before_fill: bool = False
    parse_dismiss_selector: str | None = None
    basic_info: BasicInfoAdapterSpec | None = None
    self_evaluation: SelectorSpec | None = None
    skills: SelectorSpec | None = None
    save_button: SelectorSpec | None = None
    section_save_buttons: dict[str, SelectorSpec] = Field(default_factory=dict)
    employment: EmploymentAdapterSpec | None = None
    education: EducationAdapterSpec | None = None
    projects: ProjectAdapterSpec | None = None
    apply: ApplySpec | None = None
    hazards: list[HazardRule] = Field(default_factory=list)
    readback_checks: list[ReadbackFieldSpec] = Field(default_factory=list)
    safety_rules: list[str] = Field(default_factory=list)
    portal_rules: PortalRules = Field(default_factory=PortalRules)
    observed_notes: list[str] = Field(default_factory=list)

    @field_validator("verified_on")
    @classmethod
    def _valid_iso_date(cls, value: str | None) -> str | None:
        if value is not None:
            date.fromisoformat(value)
        return value


class LintIssue(BaseModel):
    severity: Literal["error", "warning"]
    rule: str
    location: str
    message: str
    token: str | None = None


class LintReport(BaseModel):
    passed: bool
    error_count: int
    warning_count: int
    issues: list[LintIssue] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)
