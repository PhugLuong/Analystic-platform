"""Knowledge items: Markdown body + YAML front matter (task T09, decision D12)."""
from __future__ import annotations

import re
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

Tier = Literal["domain", "method"]
Kind = Literal["describe", "analyze", "report"]
Source = Literal["builtin", "custom"]

SLUG = re.compile(r"^[a-z0-9_]{1,60}$")
MAX_BODY = 2000


class KnowledgeError(ValueError):
    """Invalid knowledge item; the message is Vietnamese and safe to show."""


class Reference(BaseModel):
    """A checked public source for a general knowledge item (T26b, D17)."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    url: str = Field(pattern=r"^https://")
    accessed: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class KnowledgeItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    tier: Tier
    pack: str
    title: str = Field(min_length=1, max_length=120)
    tags: list[str] = Field(default_factory=list)
    always_apply: bool = False
    kinds: list[Kind] = Field(default_factory=list)
    body: str = Field(min_length=1, max_length=MAX_BODY)
    source: Source = "builtin"
    references: list[Reference] = Field(default_factory=list)

    @field_validator("title", "body")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("không được rỗng")
        return value.strip()

    @field_validator("pack")
    @classmethod
    def valid_pack(cls, value: str) -> str:
        if not SLUG.fullmatch(value):
            raise ValueError("pack chỉ gồm [a-z0-9_]")
        return value

    def prompt_line(self) -> str:
        """One line for the SQL prompts: title and the body joined into a single paragraph."""
        body = " ".join(line.strip() for line in self.body.splitlines() if line.strip())
        return f"{self.title}: {body}"

    def to_markdown(self) -> str:
        meta = {
            "title": self.title,
            "tier": self.tier,
            "tags": self.tags,
            "always_apply": self.always_apply,
        }
        if self.kinds:
            meta["kinds"] = list(self.kinds)
        if self.references:
            meta["references"] = [reference.model_dump() for reference in self.references]
        head = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False).strip()
        return f"---\n{head}\n---\n\n{self.body.strip()}\n"


def parse_markdown(text: str, *, pack: str, slug: str, source: Source) -> KnowledgeItem:
    """Parse `---` front matter + body. Raise KnowledgeError with a readable reason."""
    if not SLUG.fullmatch(slug):
        raise KnowledgeError(f"Tên mục tri thức không hợp lệ: {slug}")
    text = text.lstrip("﻿")
    if not text.startswith("---"):
        raise KnowledgeError(f"Mục {pack}/{slug} thiếu phần đầu YAML")
    parts = text.split("---", 2)
    if len(parts) < 3:
        raise KnowledgeError(f"Mục {pack}/{slug} thiếu dấu đóng phần đầu YAML")
    try:
        meta = yaml.safe_load(parts[1]) or {}
    except yaml.YAMLError as exc:
        raise KnowledgeError(f"Mục {pack}/{slug}: YAML lỗi") from exc
    if not isinstance(meta, dict):
        raise KnowledgeError(f"Mục {pack}/{slug}: phần đầu phải là bảng khóa–giá trị")
    try:
        return KnowledgeItem(id=f"{pack}/{slug}", pack=pack, body=parts[2].strip(), source=source, **meta)
    except (TypeError, ValueError) as exc:
        raise KnowledgeError(f"Mục {pack}/{slug} không hợp lệ: {exc}") from exc
