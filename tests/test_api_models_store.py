from concurrent.futures import ThreadPoolExecutor

import pytest
import yaml
from pydantic import ValidationError

from viqa.api.models import ModelRegistry
from viqa.api.store import SessionLimitError, SessionStore
from viqa.config import Settings


def registry_file(tmp_path, **overrides):
    data = {
        "default": "fake",
        "models": [
            {
                "id": "fake",
                "label": "Fake",
                "model": "provider/fake",
                "json_mode": "json_object",
                "api_base_env": "FAKE_BASE",
                "api_key_env": "FAKE_KEY",
                "requires_env": ["FAKE_BASE", "FAKE_KEY"],
            }
        ],
    }
    data.update(overrides)
    path = tmp_path / "models.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_model_registry_validates_availability_settings_and_public_shape(monkeypatch, tmp_path):
    registry = ModelRegistry.load(registry_file(tmp_path))
    monkeypatch.delenv("FAKE_BASE", raising=False)
    monkeypatch.delenv("FAKE_KEY", raising=False)
    assert registry.available("fake") is False
    monkeypatch.setenv("FAKE_BASE", "https://fake.invalid/v1")
    monkeypatch.setenv("FAKE_KEY", "sk-test-SECRET")
    assert registry.available("fake") is True

    settings = registry.settings_for("fake", Settings(api_key_env="BASE_KEY"))
    assert settings.model == "provider/fake"
    assert settings.json_mode == "json_object"
    assert settings.api_key_env == "FAKE_KEY"
    assert settings.api_base == "https://fake.invalid/v1"
    assert registry.public_list() == [
        {"id": "fake", "label": "Fake", "available": True, "default": True, "hosting": "cloud"}
    ]

    with pytest.raises(KeyError):
        registry.available("missing")
    with pytest.raises(ValidationError):
        ModelRegistry.load(registry_file(tmp_path, unexpected=True))
    with pytest.raises(ValueError, match="default"):
        ModelRegistry.load(registry_file(tmp_path, default="missing"))
    duplicate = yaml.safe_load(registry_file(tmp_path).read_text(encoding="utf-8"))
    duplicate["models"].append(dict(duplicate["models"][0]))
    duplicate_path = tmp_path / "duplicate.yaml"
    duplicate_path.write_text(yaml.safe_dump(duplicate), encoding="utf-8")
    with pytest.raises(ValueError, match="id"):
        ModelRegistry.load(duplicate_path)


def test_repository_mistral_model_uses_json_schema():
    registry = ModelRegistry.load("config/models.yaml")

    assert registry.settings_for("mistral-small-3.2", Settings()).json_mode == "json_schema"


def test_session_store_does_not_evict_old_sessions_or_results_and_is_thread_safe():
    store = SessionStore(":memory:", max_results=100)
    first = store.create_session()
    second = store.create_session()
    assert store.add(first, {"rows": [[1]], "question": "a"}) == "kq_1"
    assert store.add(second, {"rows": [[2]], "question": "b"}) == "kq_1"

    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(lambda n: store.add(first, {"rows": [[n]], "question": str(n)}), range(20)))
    assert len(set(ids)) == 20
    assert "rows" not in store.list(first)[0]
    assert store.get(first, "kq_1")["rows"] == [[1]]

    for n in range(99):
        store.add(second, {"rows": [[n]]})
    assert len(store.list(second)) == 100
    with pytest.raises(SessionLimitError):
        store.add(second, {"rows": [[999]]})
    for _ in range(50):
        store.create_session()
    assert store.list(first)
    with pytest.raises(KeyError):
        store.get(second, "missing")
    store.close()
