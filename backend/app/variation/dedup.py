"""Duplicate detection via swappable requirement embeddings and AST patch fingerprints."""

import math
import re
from abc import ABC, abstractmethod
from collections import Counter
from dataclasses import dataclass
from typing import Any
import httpx

_TOKEN_RE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]{1,}")
_DIFF_FILE_RE = re.compile(r"^\+\+\+\s+b/(.+)$", re.MULTILINE)
_DIFF_SYMBOL_RE = re.compile(r"^[+-]\s*(?:async\s+def|def|class)\s+([a-zA-Z_][a-zA-Z0-9_]*)", re.MULTILINE)
_DIFF_ROUTE_RE = re.compile(r'^[+-]\s*@(?:app|router)\.(get|post|put|patch|delete)\(["\']([^"\']+)', re.MULTILINE)


class BaseEmbeddingProvider(ABC):
    """Swappable text embedding provider interface."""

    @abstractmethod
    def embed_texts(self, texts: list[str]) -> list[dict[str, float] | list[float]]:
        """Embed a batch of texts into numeric vectors or sparse term maps."""


class TfidfLocalEmbeddingProvider(BaseEmbeddingProvider):
    """Zero-dependency offline TF-IDF embedding fallback."""

    @staticmethod
    def _tokenize(text: str) -> list[str]:
        return [t.lower() for t in _TOKEN_RE.findall(text)]

    def embed_texts(self, texts: list[str]) -> list[dict[str, float]]:
        tokenized = [self._tokenize(t) for t in texts]
        n_docs = max(1, len(tokenized))
        df: Counter[str] = Counter()
        for doc_tokens in tokenized:
            df.update(set(doc_tokens))

        vectors: list[dict[str, float]] = []
        for doc_tokens in tokenized:
            tf = Counter(doc_tokens)
            total = max(1, len(doc_tokens))
            vec: dict[str, float] = {}
            norm_sq = 0.0
            for term, count in tf.items():
                idf = math.log((1 + n_docs) / (1 + df[term])) + 1.0
                weight = (count / total) * idf
                vec[term] = weight
                norm_sq += weight * weight
            norm = math.sqrt(norm_sq) or 1.0
            vectors.append({k: v / norm for k, v in vec.items()})
        return vectors


class OpenAIEmbeddingProvider(BaseEmbeddingProvider):
    """OpenAI-compatible /v1/embeddings provider."""

    def __init__(self, api_key: str, model: str = "text-embedding-3-small", base_url: str = "") -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = (base_url or "https://api.openai.com/v1").rstrip("/")

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                f"{self.base_url}/embeddings",
                json={"model": self.model, "input": texts},
                headers=headers,
            )
        resp.raise_for_status()
        data = resp.json()["data"]
        return [item["embedding"] for item in sorted(data, key=lambda d: d["index"])]


def cosine_similarity(v1: dict[str, float] | list[float], v2: dict[str, float] | list[float]) -> float:
    """Compute cosine similarity for either sparse TF-IDF dicts or dense float lists."""
    if isinstance(v1, dict) and isinstance(v2, dict):
        if not v1 or not v2:
            return 0.0
        common = set(v1.keys()) & set(v2.keys())
        dot = sum(v1[k] * v2[k] for k in common)
        n1 = math.sqrt(sum(val * val for val in v1.values()))
        n2 = math.sqrt(sum(val * val for val in v2.values()))
        return round(dot / (n1 * n2), 4) if n1 and n2 else 0.0
    if isinstance(v1, list) and isinstance(v2, list) and len(v1) == len(v2) and v1:
        dot = sum(a * b for a, b in zip(v1, v2))
        n1 = math.sqrt(sum(a * a for a in v1))
        n2 = math.sqrt(sum(b * b for b in v2))
        return round(dot / (n1 * n2), 4) if n1 and n2 else 0.0
    return 0.0


@dataclass(frozen=True)
class PatchFingerprint:
    """Structural summary of files, symbols, and routes altered by a patch."""

    files_touched: frozenset[str]
    symbols_changed: frozenset[str]
    routes_changed: frozenset[str]
    hunk_count: int


def compute_patch_fingerprint(patch_text: str) -> PatchFingerprint:
    """Extract structural AST/diff shape from a unified diff patch."""
    files = frozenset(m.strip() for m in _DIFF_FILE_RE.findall(patch_text))
    symbols = frozenset(_DIFF_SYMBOL_RE.findall(patch_text))
    routes = frozenset(f"{m.upper()} {p}" for m, p in _DIFF_ROUTE_RE.findall(patch_text))
    hunks = patch_text.count("\n@@ ") + (1 if patch_text.startswith("@@ ") else 0)
    return PatchFingerprint(
        files_touched=files,
        symbols_changed=symbols,
        routes_changed=routes,
        hunk_count=hunks,
    )


def _jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a and not b:
        return 0.0
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def structural_similarity(fp_a: PatchFingerprint, fp_b: PatchFingerprint) -> float:
    """Compare two patch fingerprints across files, symbols, and routes."""
    file_sim = _jaccard(fp_a.files_touched, fp_b.files_touched)
    sym_sim = _jaccard(fp_a.symbols_changed | fp_a.routes_changed, fp_b.symbols_changed | fp_b.routes_changed)
    if fp_a.symbols_changed or fp_b.symbols_changed or fp_a.routes_changed or fp_b.routes_changed:
        return round(0.5 * file_sim + 0.5 * sym_sim, 4)
    return round(file_sim, 4)


def check_duplicate(
    candidate_requirements: str,
    candidate_patch: str,
    existing_items: list[tuple[str, str, str]],  # [(task_id, requirements_md, patch_text)]
    *,
    threshold: float = 0.82,
    embedder: BaseEmbeddingProvider | None = None,
) -> tuple[bool, float, str | None]:
    """Return (is_duplicate, max_similarity, nearest_task_id) against existing tasks."""
    if not existing_items:
        return False, 0.0, None

    emb = embedder or TfidfLocalEmbeddingProvider()
    texts = [candidate_requirements] + [req for _, req, _ in existing_items]
    vectors = emb.embed_texts(texts)
    cand_vec = vectors[0]
    cand_fp = compute_patch_fingerprint(candidate_patch)

    max_sim = 0.0
    nearest_id: str | None = None
    for (task_id, _req, patch), vec in zip(existing_items, vectors[1:]):
        text_sim = cosine_similarity(cand_vec, vec)
        patch_sim = structural_similarity(cand_fp, compute_patch_fingerprint(patch))
        combined = round(0.65 * text_sim + 0.35 * patch_sim, 4)
        if combined > max_sim:
            max_sim = combined
            nearest_id = task_id

    return max_sim >= threshold, max_sim, nearest_id


def build_similarity_matrix(
    items: list[tuple[str, str, str, str]],  # [(task_id, title, requirements_md, patch_text)]
    *,
    embedder: BaseEmbeddingProvider | None = None,
) -> dict[str, Any]:
    """Compute pairwise N x N similarity matrix across a set of tasks."""
    if not items:
        return {"task_ids": [], "titles": [], "matrix": []}

    emb = embedder or TfidfLocalEmbeddingProvider()
    vectors = emb.embed_texts([req for _, _, req, _ in items])
    fps = [compute_patch_fingerprint(patch) for _, _, _, patch in items]
    n = len(items)
    matrix: list[list[float]] = [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]

    for i in range(n):
        for j in range(i + 1, n):
            text_sim = cosine_similarity(vectors[i], vectors[j])
            patch_sim = structural_similarity(fps[i], fps[j])
            combined = round(0.65 * text_sim + 0.35 * patch_sim, 4)
            matrix[i][j] = combined
            matrix[j][i] = combined

    return {
        "task_ids": [item[0] for item in items],
        "titles": [item[1] for item in items],
        "matrix": matrix,
    }
