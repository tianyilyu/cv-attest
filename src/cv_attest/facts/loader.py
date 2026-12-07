"""Source verification, LaTeX text extraction, and packet generation."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from datetime import date
from pathlib import Path
from typing import Any

import yaml
from pypdf import PdfReader

logging.getLogger("pypdf").setLevel(logging.ERROR)

from cv_attest.models import (
    AttachmentInfo,
    FactsConfig,
    PortalEmploymentPacket,
    PortalProjectPacket,
    PortalPacket,
    ResumeSourceConfig,
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def strip_latex_to_text(tex_content: str) -> str:
    """Convert resume.tex into plain searchable text while keeping all factual tokens intact."""
    lines = []
    for raw_line in tex_content.splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("%"):
            continue
        lines.append(raw_line)
    text = "\n".join(lines)

    # Unwrap \extlink{url}{label} and \link{url}{label} -> label
    text = re.sub(r"\\(?:extlink|link)\{[^}]*\}\{([^}]*)\}", r"\1", text)
    # Strip math wrappers and common symbols into plain text equivalents
    text = text.replace(r"\to", "→")
    text = text.replace(r"\le", "≤")
    text = text.replace(r"\ge", "≥")
    text = text.replace(r"\times", "×")
    text = text.replace(r"\%", "%")
    text = text.replace(r"\&", "&")
    text = text.replace(r"\$", "$")
    text = text.replace("$", "")
    # Unwrap formatting macros repeatedly (handles nested braces up to 3 levels)
    for _ in range(3):
        text = re.sub(
            r"\\(?:textbf|textit|texttt|uline|name|tagline|keywords|sectionTitle|mobile|email|birthday|icontext)\{([^{}]*)\}",
            r" \1 ",
            text,
        )
    text = re.sub(r"\\(?:quad|qquad|hfill|textbullet|newline|newpage|makeheader|item)\b", " ", text)
    text = re.sub(r"\\begin\{[^}]*\}|\\end\{[^}]*\}", " ", text)
    text = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?", " ", text)
    text = re.sub(r"[{}]", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def parse_field_bank_sections(markdown_text: str) -> dict[str, str]:
    """Parse `## <Section>` blocks from a markdown field bank."""
    sections: dict[str, str] = {}
    current_title: str | None = None
    buffer: list[str] = []
    for line in markdown_text.splitlines():
        if line.startswith("## "):
            if current_title is not None:
                sections[current_title] = "\n".join(buffer).strip()
            current_title = line[3:].strip()
            buffer = []
        elif current_title is not None:
            buffer.append(line)
    if current_title is not None:
        sections[current_title] = "\n".join(buffer).strip()
    return sections


def extract_pdf_facts(pdf_path: Path) -> dict[str, Any]:
    """Extract page count, size, text, and detected contact fields from an authoritative PDF."""
    reader = PdfReader(pdf_path)
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    phones = sorted(set(re.findall(r"(?<!\d)1[3-9]\d{9}(?!\d)", text)))
    emails = sorted(set(re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)))
    return {
        "pages": len(reader.pages),
        "bytes": pdf_path.stat().st_size,
        "text": text,
        "phones": phones,
        "emails": emails,
    }


def load_resume_source(workspace: Path) -> ResumeSourceConfig:
    path = workspace / "profile" / "resume_source.json"
    return ResumeSourceConfig.model_validate_json(path.read_text(encoding="utf-8"))


def load_facts(workspace: Path) -> FactsConfig:
    yaml_path = workspace / "profile" / "facts.yaml"
    json_path = workspace / "profile" / "facts.json"
    if yaml_path.exists():
        raw = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        return FactsConfig.model_validate(raw)
    if json_path.exists():
        return FactsConfig.model_validate_json(json_path.read_text(encoding="utf-8"))
    raise FileNotFoundError("Expected profile/facts.yaml or profile/facts.json in workspace.")


def verify_source_fingerprints(workspace: Path, source: ResumeSourceConfig) -> dict[str, str]:
    """Verify PDF (and optional TeX) files on disk match pinned SHA-256 digests."""
    pdf_path = Path(source.pdf_path)
    if not pdf_path.is_absolute():
        pdf_path = (workspace / pdf_path).resolve()
    if not pdf_path.exists():
        raise FileNotFoundError(f"Authoritative PDF not found: {pdf_path}")
    pdf_digest = sha256_file(pdf_path)
    if pdf_digest != source.sha256:
        raise ValueError(
            f"PDF SHA-256 mismatch: expected {source.sha256}, got {pdf_digest}. "
            "Review facts.yaml and update resume_source.json before regenerating."
        )
    result = {"pdf_sha256": pdf_digest, "pdf_path": str(pdf_path)}
    if source.tex_path:
        tex_path = Path(source.tex_path)
        if not tex_path.is_absolute():
            tex_path = (workspace / tex_path).resolve()
        if not tex_path.exists():
            raise FileNotFoundError(f"Authoritative TeX source not found: {tex_path}")
        tex_digest = sha256_file(tex_path)
        if source.tex_sha256 and tex_digest != source.tex_sha256:
            raise ValueError(
                f"TeX SHA-256 mismatch: expected {source.tex_sha256}, got {tex_digest}. "
                "Review facts.yaml and update resume_source.json before regenerating."
            )
        result["tex_sha256"] = tex_digest
        result["tex_path"] = str(tex_path)
    return result


def build_portal_packet(
    workspace: Path,
    *,
    write_output: bool = True,
    derived_on: str | None = None,
) -> PortalPacket:
    """Build a source-pinned PortalPacket from profile/facts.yaml + authoritative PDF/TeX."""
    source = load_resume_source(workspace)
    facts = load_facts(workspace)
    pinned = verify_source_fingerprints(workspace, source)
    pdf_path = Path(pinned["pdf_path"])
    pdf_info = extract_pdf_facts(pdf_path)

    # Cross-check contact info against extracted PDF text when unambiguous
    if facts.contact.mobile not in pdf_info["text"]:
        raise ValueError(f"Configured mobile {facts.contact.mobile} not found in authoritative PDF.")
    if facts.contact.email not in pdf_info["text"]:
        raise ValueError(f"Configured email {facts.contact.email} not found in authoritative PDF.")

    employment_packets: list[PortalEmploymentPacket] = []
    for emp in facts.employment:
        desc = emp.variants.get(emp.default_variant) or next(iter(emp.variants.values()), "")
        employment_packets.append(
            PortalEmploymentPacket(
                id=emp.id,
                company=emp.company,
                department=emp.department,
                title=emp.title,
                start_month=emp.start_month,
                end_month=emp.end_month,
                exact_start_date=emp.exact_start_date,
                exact_end_date=emp.exact_end_date,
                is_current=emp.is_current,
                description=desc,
                description_characters=len(desc),
                variants=emp.variants,
            )
        )

    packet = PortalPacket(
        derived_on=derived_on or date.today().isoformat(),
        source_sha256=pinned["pdf_sha256"],
        tex_sha256=pinned.get("tex_sha256"),
        source_pdf=str(pdf_path),
        source_tex=pinned.get("tex_path"),
        authority_note="Source-pinned derived packet; authoritative TeX/PDF remains the single source of truth.",
        contact=facts.contact,
        education=facts.education,
        employment=employment_packets,
        projects=[
            PortalProjectPacket(
                **project.model_dump(),
                description=(text := project.variants.get(project.default_variant)
                             or next(iter(project.variants.values()), "")),
                description_characters=len(text),
            )
            for project in facts.projects
        ],
        summary_variants=facts.summary_variants,
        skills=facts.skills,
        attachment=AttachmentInfo(
            path=str(pdf_path),
            sha256=pinned["pdf_sha256"],
            pages=pdf_info["pages"],
            bytes=pdf_info["bytes"],
        ),
        unknown_fields_do_not_invent=facts.unknown_fields_do_not_invent,
    )

    if write_output:
        private_dir = workspace / "private"
        private_dir.mkdir(exist_ok=True, mode=0o700)
        os.chmod(private_dir, 0o700)
        target = private_dir / "portal_packet.json"
        target.write_text(
            json.dumps(packet.model_dump(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.chmod(target, 0o600)

    return packet
