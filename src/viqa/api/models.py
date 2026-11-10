from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from viqa.config import Settings


class _ModelEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    label: str
    model: str
    json_mode: Literal["json_schema", "json_object", "prompt"]
    api_base_env: str | None = None
    api_key_env: str | None = None
    requires_env: list[str] = []
    hosting: Literal["cloud", "self_hosted"] = "cloud"


class _RegistryData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default: str
    models: list[_ModelEntry]

    @model_validator(mode="after")
    def validate_ids(self) -> _RegistryData:
        ids = [model.id for model in self.models]
        if len(ids) != len(set(ids)):
            raise ValueError("id mô hình phải duy nhất")
        if self.default not in ids:
            raise ValueError("default phải là id mô hình đã khai báo")
        return self


class ModelRegistry:
    def __init__(self, data: _RegistryData):
        self.default = data.default
        self._models = {model.id: model for model in data.models}

    @classmethod
    def load(cls, path: str | Path) -> ModelRegistry:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        return cls(_RegistryData.model_validate(raw))

    def _get(self, model_id: str) -> _ModelEntry:
        try:
            return self._models[model_id]
        except KeyError as exc:
            raise KeyError(model_id) from exc

    def available(self, model_id: str) -> bool:
        return all(bool(os.environ.get(name, "")) for name in self._get(model_id).requires_env)

    def settings_for(self, model_id: str, base: Settings) -> Settings:
        model = self._get(model_id)
        return replace(
            base,
            model=model.model,
            json_mode=model.json_mode,
            api_key_env=model.api_key_env or base.api_key_env,
            api_base=os.environ.get(model.api_base_env, "") if model.api_base_env else base.api_base,
        )

    def public_list(self) -> list[dict[str, object]]:
        return [
            {
                "id": model.id,
                "label": model.label,
                "available": self.available(model.id),
                "default": model.id == self.default,
                "hosting": model.hosting,
            }
            for model in self._models.values()
        ]

    def sensitive_values(self, model_id: str, base: Settings) -> list[str]:
        model = self._get(model_id)
        names = set(model.requires_env)
        if model.api_key_env:
            names.add(model.api_key_env)
        values = [os.environ.get(name, "") for name in names]
        values.extend([base.api_base, os.environ.get(model.api_base_env, "") if model.api_base_env else ""])
        return [value for value in values if value]
