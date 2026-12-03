"""Upstream feature novelty checker across source AST, docs, CHANGES, origin/main, and optional GitHub issues."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, Field

from app.pipeline.agent_schemas import FeatureIdea

_DISALLOWED_BUGFIX_RE = re.compile(
    r"\b(?:fix(?:es|ed|ing)?\s+(?:a\s+|the\s+)?bug|bugfix|bug-fix|regression\s+fix|exploit|vulnerability)\b",
    re.IGNORECASE,
)
_TRIVIAL_RENAME_RE = re.compile(
    r"\b(?:just\s+rename|rename\s+\w+\s+to\s+\w+\s+only|alias\s+without\s+behavior|typo\s+fix)\b",
    re.IGNORECASE,
)
_FLAG_RE = re.compile(r"--[a-z][a-z0-9-]{2,}")
_IDENT_STOPWORDS = {
    "click",
    "command",
    "option",
    "argument",
    "group",
    "context",
    "parameter",
    "param",
    "support",
    "feature",
    "behavior",
    "validation",
    "default",
    "value",
    "values",
    "format",
    "output",
}


class NoveltyEvidence(BaseModel):
    """Auditable evidence proving an idea does not already exist upstream."""

    is_novel: bool
    rejection_reason: str = ""
    checked_sources: list[str] = Field(default_factory=list)
    existing_symbols_checked: int = 0
    matched_existing_symbols: list[str] = Field(default_factory=list)
    matched_docs_hits: list[str] = Field(default_factory=list)
    matched_changes_hits: list[str] = Field(default_factory=list)
    matched_upstream_commits: list[str] = Field(default_factory=list)
    github_issues_checked: bool = False
    github_issue_hits: list[str] = Field(default_factory=list)


def build_upstream_knowledge(repo_dir: Path, repo_map: dict[str, Any]) -> dict[str, Any]:
    """Collect public API symbols, flags, docs summaries, and CHANGES lines from upstream repo."""
    symbols: set[str] = set()
    for mod in repo_map.get("modules", []):
        path = str(mod.get("path", ""))
        if path.startswith("tests/"):
            continue
        for fn in mod.get("functions", []):
            name = str(fn.get("name", ""))
            if name and not name.startswith("_"):
                symbols.add(name)
        for cls in mod.get("classes", []):
            cname = str(cls.get("name", ""))
            if cname and not cname.startswith("_"):
                symbols.add(cname)
            for m in cls.get("methods", []):
                mname = str(m.get("name", ""))
                if mname and not mname.startswith("_"):
                    symbols.add(f"{cname}.{mname}")
                    symbols.add(mname)

    docs_texts: dict[str, str] = {}
    for pattern in ("README*", "CHANGES*", "docs/**/*.rst", "docs/**/*.md"):
        for doc_path in sorted(repo_dir.glob(pattern)):
            if doc_path.is_file():
                rel = doc_path.relative_to(repo_dir).as_posix()
                docs_texts[rel] = doc_path.read_text(encoding="utf-8", errors="replace")

    flags: set[str] = set()
    for path_str in repo_map.get("file_tree", []):
        if path_str.startswith("src/") and path_str.endswith(".py"):
            content = (repo_dir / path_str).read_text(encoding="utf-8", errors="replace")
            flags.update(_FLAG_RE.findall(content))

    return {
        "symbols": sorted(symbols),
        "flags": sorted(flags),
        "docs": docs_texts,
    }


def _extract_candidate_terms(idea: FeatureIdea) -> list[str]:
    terms: list[str] = []
    explicit: set[str] = set()
    for s in idea.proposed_symbols:
        clean = s.strip()
        if clean:
            terms.append(clean)
            explicit.add(clean.lower())
    for f in idea.proposed_flags:
        clean = f.strip()
        if clean:
            terms.append(clean)
            explicit.add(clean.lower())
    for m in re.findall(r"`([A-Za-z_][A-Za-z0-9_.]*|--[a-z][a-z0-9-]+)`", f"{idea.title} {idea.summary}"):
        terms.append(m)
    # Deduplicate preserving order; keep explicit proposed_symbols/flags unconditionally
    seen: set[str] = set()
    out: list[str] = []
    for t in terms:
        low = t.lower()
        if low in seen or len(low) < 4:
            continue
        if low in _IDENT_STOPWORDS and low not in explicit:
            continue
        seen.add(low)
        out.append(t)
    return out


def _significant_title_keywords(title: str) -> list[str]:
    words = [w.lower() for w in re.findall(r"[a-zA-Z][a-zA-Z0-9_-]{3,}", title)]
    return [w for w in words if w not in _IDENT_STOPWORDS][:5]


def check_idea_novelty(
    idea: FeatureIdea,
    repo_dir: Path,
    repo_map: dict[str, Any],
    *,
    repo_full_name: str = "pallets/click",
    base_commit: str = "",
    upstream_knowledge: dict[str, Any] | None = None,
    check_github_issues: bool = False,
) -> NoveltyEvidence:
    """Verify a proposed feature is not a bug-fix, rename, or already implemented upstream."""
    checked_sources = ["source_ast", "docs", "changes"]
    knowledge = upstream_knowledge or build_upstream_knowledge(repo_dir, repo_map)
    symbol_set = set(knowledge.get("symbols", []))
    symbol_lower = {s.lower(): s for s in symbol_set}
    flag_set = set(knowledge.get("flags", []))
    docs_map: dict[str, str] = knowledge.get("docs", {})

    combined_text = f"{idea.title}\n{idea.summary}\n{idea.rationale}"
    if idea.category == "bug_fix" or _DISALLOWED_BUGFIX_RE.search(combined_text):
        return NoveltyEvidence(
            is_novel=False,
            rejection_reason="Idea resembles a prohibited bug-fix or exploit task rather than a new feature/behavior change.",
            checked_sources=checked_sources,
            existing_symbols_checked=len(symbol_set),
        )
    if _TRIVIAL_RENAME_RE.search(combined_text):
        return NoveltyEvidence(
            is_novel=False,
            rejection_reason="Idea appears to be a trivial rename without substantive behavioral change.",
            checked_sources=checked_sources,
            existing_symbols_checked=len(symbol_set),
        )

    cand_terms = _extract_candidate_terms(idea)
    matched_symbols: list[str] = []
    matched_docs: list[str] = []
    matched_changes: list[str] = []
    matched_commits: list[str] = []
    github_hits: list[str] = []

    for term in cand_terms:
        low = term.lower()
        if term in flag_set or low in symbol_lower:
            matched_symbols.append(term)

    # Check docs & CHANGES for explicit symbol/flag or strong multi-keyword match
    title_kw = _significant_title_keywords(idea.title)
    for rel, content in docs_map.items():
        low_doc = content.lower()
        is_changes = "changes" in rel.lower()
        target_list = matched_changes if is_changes else matched_docs
        for term in cand_terms:
            if term.lower() in low_doc:
                target_list.append(f"{rel}: `{term}`")
        if len(title_kw) >= 3:
            for line in content.splitlines():
                line_low = line.lower()
                if sum(1 for kw in title_kw if kw in line_low) >= 3:
                    snippet = line.strip()[:120]
                    if snippet:
                        target_list.append(f"{rel}: {snippet}")
                        break

    # Check upstream git origin/main commits ahead of base_commit (available locally in clone)
    if (repo_dir / ".git").exists():
        rev_range = f"{base_commit}..origin/main" if base_commit else "origin/main"
        log_proc = subprocess.run(
            ["git", "-C", str(repo_dir), "log", rev_range, "-n", "120", "--oneline"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
        if log_proc.returncode == 0:
            checked_sources.append("git_origin_main")
            for commit_line in log_proc.stdout.splitlines():
                cl = commit_line.lower()
                if any(t.lower() in cl for t in cand_terms) or (
                    len(title_kw) >= 3 and sum(1 for kw in title_kw if kw in cl) >= 3
                ):
                    matched_commits.append(commit_line.strip()[:120])

    # Optional lightweight GitHub issue/PR search
    gh_checked = False
    if check_github_issues and title_kw:
        query_words = "+".join(title_kw[:4])
        url = f"https://api.github.com/search/issues?q=repo:{repo_full_name}+{query_words}&per_page=5"
        try:
            with httpx.Client(timeout=3.0) as client:
                resp = client.get(url, headers={"Accept": "application/vnd.github+json"})
            if resp.status_code == 200:
                gh_checked = True
                checked_sources.append("github_issues_prs")
                for item in resp.json().get("items", []):
                    title = str(item.get("title", ""))
                    if sum(1 for kw in title_kw if kw in title.lower()) >= 2:
                        github_hits.append(f"#{item.get('number')}: {title[:100]}")
        except Exception:
            gh_checked = False

    # Reject if any proposed new symbol/flag already exists in source, docs, changelog, or origin/main
    exact_conflicts = matched_symbols + matched_commits
    if exact_conflicts:
        return NoveltyEvidence(
            is_novel=False,
            rejection_reason=f"Proposed feature/symbol appears to already exist upstream: {', '.join(exact_conflicts[:3])}",
            checked_sources=checked_sources,
            existing_symbols_checked=len(symbol_set),
            matched_existing_symbols=matched_symbols[:10],
            matched_docs_hits=matched_docs[:10],
            matched_changes_hits=matched_changes[:10],
            matched_upstream_commits=matched_commits[:10],
            github_issues_checked=gh_checked,
            github_issue_hits=github_hits[:10],
        )

    if len(matched_changes) >= 2:
        return NoveltyEvidence(
            is_novel=False,
            rejection_reason=f"Idea matches existing CHANGES documentation: {', '.join(matched_changes[:2])}",
            checked_sources=checked_sources,
            existing_symbols_checked=len(symbol_set),
            matched_existing_symbols=matched_symbols[:10],
            matched_docs_hits=matched_docs[:10],
            matched_changes_hits=matched_changes[:10],
            matched_upstream_commits=matched_commits[:10],
            github_issues_checked=gh_checked,
            github_issue_hits=github_hits[:10],
        )

    return NoveltyEvidence(
        is_novel=True,
        rejection_reason="",
        checked_sources=checked_sources,
        existing_symbols_checked=len(symbol_set),
        matched_existing_symbols=matched_symbols[:10],
        matched_docs_hits=matched_docs[:10],
        matched_changes_hits=matched_changes[:10],
        matched_upstream_commits=matched_commits[:10],
        github_issues_checked=gh_checked,
        github_issue_hits=github_hits[:10],
    )
