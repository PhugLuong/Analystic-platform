"""Local text embeddings for knowledge retrieval (T26d, decision D18).

A separate small model turns text into vectors; the main LLM never does retrieval. Models run
on the CPU through onnxruntime with their Hugging Face tokenizer, so no torch and no API calls.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

Role = Literal["query", "passage"]
MAX_TOKENS = 512


@dataclass(frozen=True)
class EmbedModel:
    code: str
    repo: str
    dim: int
    pooling: Literal["mean", "cls"]
    query_prefix: str
    passage_prefix: str
    files: tuple[str, ...]
    min_sim: float  # cosine floor calibrated on the dev split of bench/retrieval (T26d)
    hybrid_bm25: float  # BM25 floor used with min_sim in hybrid mode, calibrated together


MODELS: dict[str, EmbedModel] = {
    "e5-small": EmbedModel("e5-small", "intfloat/multilingual-e5-small", 384, "mean", "query: ", "passage: ",
                           ("onnx/model.onnx",), 0.82, 10.0),
    "e5-base": EmbedModel("e5-base", "intfloat/multilingual-e5-base", 768, "mean", "query: ", "passage: ",
                          ("onnx/model.onnx",), 0.82, 10.0),
    "bge-m3": EmbedModel("bge-m3", "BAAI/bge-m3", 1024, "cls", "", "",
                         ("onnx/model.onnx", "onnx/model.onnx_data"), 0.44, 12.0),
}
COMMON_FILES = ("onnx/tokenizer.json", "onnx/config.json")


class EmbedError(RuntimeError):
    """The embedding model cannot be used (missing files or runtime); callers fall back to BM25."""


class Embedder(Protocol):
    name: str
    dim: int

    def embed(self, texts: list[str], role: Role) -> list[list[float]]: ...


def model_dir(root: str | Path, code: str) -> Path:
    return Path(root) / code


class OnnxEmbedder:
    """One of MODELS, loaded from `<root>/<code>/onnx/`. Vectors are L2-normalised."""

    def __init__(self, code: str, root: str | Path, batch_size: int = 16):
        if code not in MODELS:
            raise EmbedError(f"Không có mô hình embedding '{code}'")
        self.spec = MODELS[code]
        self.name = code
        self.dim = self.spec.dim
        self.batch_size = batch_size
        base = model_dir(root, code)
        missing = [name for name in (*self.spec.files, "onnx/tokenizer.json") if not (base / name).is_file()]
        if missing:
            raise EmbedError(f"Thiếu file mô hình {code}: {', '.join(missing)} "
                             f"(chạy: python -m viqa.knowledge.embed pull {code})")
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError as exc:  # pragma: no cover - depends on the environment
            raise EmbedError(f"Thiếu thư viện cho embedding: {exc.name}") from exc
        self._np = np
        options = ort.SessionOptions()
        options.log_severity_level = 3
        self._session = ort.InferenceSession(str(base / "onnx/model.onnx"), options, providers=["CPUExecutionProvider"])
        self._inputs = {item.name for item in self._session.get_inputs()}
        self._tokenizer = Tokenizer.from_file(str(base / "onnx/tokenizer.json"))
        self._tokenizer.enable_truncation(MAX_TOKENS)
        self._tokenizer.enable_padding()

    def embed(self, texts: list[str], role: Role) -> list[list[float]]:
        prefix = self.spec.query_prefix if role == "query" else self.spec.passage_prefix
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            vectors.extend(self._batch([prefix + text for text in texts[start:start + self.batch_size]]))
        return vectors

    def _batch(self, texts: list[str]) -> list[list[float]]:
        np = self._np
        encoded = self._tokenizer.encode_batch(texts)
        ids = np.array([item.ids for item in encoded], dtype=np.int64)
        mask = np.array([item.attention_mask for item in encoded], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self._inputs:
            feed["token_type_ids"] = np.zeros_like(ids)
        hidden = self._session.run(None, {key: value for key, value in feed.items() if key in self._inputs})[0]
        if hidden.ndim == 2:  # the export already pooled
            pooled = hidden
        elif self.spec.pooling == "cls":
            pooled = hidden[:, 0]
        else:
            weights = mask[..., None].astype(hidden.dtype)
            pooled = (hidden * weights).sum(axis=1) / np.clip(weights.sum(axis=1), 1e-9, None)
        pooled = pooled / np.clip(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12, None)
        return pooled.astype(np.float32).tolist()


def pull(code: str, root: str | Path) -> Path:
    """Download one model's ONNX export and tokenizer into `<root>/<code>/`."""
    from huggingface_hub import hf_hub_download

    spec = MODELS[code]
    target = model_dir(root, code)
    for name in (*spec.files, *COMMON_FILES):
        hf_hub_download(spec.repo, name, local_dir=str(target))
    return target


def main(argv: list[str] | None = None) -> int:
    """`python -m viqa.knowledge.embed pull <code> [--root DIR]`"""
    import argparse

    from viqa.config import Settings

    parser = argparse.ArgumentParser(prog="python -m viqa.knowledge.embed")
    parser.add_argument("command", choices=["pull"])
    parser.add_argument("code", choices=sorted(MODELS))
    parser.add_argument("--root", default=None)
    args = parser.parse_args(argv)
    print(pull(args.code, args.root or Settings().embed_dir))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
