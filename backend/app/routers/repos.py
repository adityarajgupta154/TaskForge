"""Repository ingestion and repo-map endpoints."""

import json
import tempfile
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlmodel import Session, select

from app.db import get_session
from app.models import Repo
from app.pipeline.analyzer import estimate_tokens, trim_repo_map_to_budget
from app.pipeline.ingestion import IngestionError, ingest_repository
from app.sandbox.base import BaseSandboxRunner
from app.sandbox.docker_runner import DockerSandboxRunner
from app.schemas import RepoCreateRequest, RepoMapResponse, RepoResponse

router = APIRouter(prefix="/repos", tags=["repos"])


def get_sandbox_runner() -> BaseSandboxRunner:
    """Dependency returning the sandbox runner implementation."""
    return DockerSandboxRunner()


def _to_response(repo: Repo) -> RepoResponse:
    return RepoResponse(
        id=repo.id,
        name=repo.name,
        source_type=repo.source_type,
        source_uri=repo.source_uri,
        local_path=repo.local_path,
        base_commit=repo.base_commit,
        language=repo.language,
        framework=repo.framework,
        test_command=repo.test_command,
        baseline_status=repo.baseline_status,
        baseline_test_count=repo.baseline_test_count,
        baseline_output=repo.baseline_output,
        loc_count=repo.loc_count,
        created_at=repo.created_at,
    )


@router.post("", response_model=RepoResponse, status_code=status.HTTP_201_CREATED)
def create_repo_endpoint(
    payload: RepoCreateRequest,
    session: Session = Depends(get_session),
    runner: BaseSandboxRunner = Depends(get_sandbox_runner),
) -> RepoResponse:
    """Add a repository via sample path, GitHub URL, or local zip path."""
    try:
        repo = ingest_repository(session, payload, runner=runner)
    except IngestionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _to_response(repo)


@router.post("/upload", response_model=RepoResponse, status_code=status.HTTP_201_CREATED)
def upload_repo_zip_endpoint(
    file: UploadFile = File(...),
    name: Optional[str] = Form(default=None),
    language: Optional[str] = Form(default=None),
    framework: Optional[str] = Form(default=None),
    test_command: Optional[str] = Form(default=None),
    run_baseline: bool = Form(default=True),
    session: Session = Depends(get_session),
    runner: BaseSandboxRunner = Depends(get_sandbox_runner),
) -> RepoResponse:
    """Upload a zipped repository archive for ingestion."""
    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp:
        tmp.write(file.file.read())
        tmp_path = Path(tmp.name)
    try:
        payload = RepoCreateRequest(
            name=name or Path(file.filename or "uploaded-repo").stem,
            source_type="zip",
            source_uri=str(tmp_path),
            language=language,
            framework=framework,
            test_command=test_command,
            run_baseline=run_baseline,
        )
        repo = ingest_repository(session, payload, runner=runner)
    except IngestionError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    finally:
        tmp_path.unlink(missing_ok=True)
    return _to_response(repo)


@router.get("", response_model=list[RepoResponse])
def list_repos_endpoint(session: Session = Depends(get_session)) -> list[RepoResponse]:
    """List all ingested repositories."""
    repos = session.exec(select(Repo).order_by(Repo.created_at.desc())).all()
    return [_to_response(r) for r in repos]


@router.get("/{repo_id}", response_model=RepoResponse)
def get_repo_endpoint(repo_id: str, session: Session = Depends(get_session)) -> RepoResponse:
    """Retrieve details and baseline status for a single repository."""
    repo = session.get(Repo, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repo '{repo_id}' not found.")
    return _to_response(repo)


@router.get("/{repo_id}/map", response_model=RepoMapResponse)
def get_repo_map_endpoint(
    repo_id: str,
    max_tokens: Optional[int] = Query(default=None, ge=100),
    priority: list[str] = Query(default=[]),
    session: Session = Depends(get_session),
) -> RepoMapResponse:
    """Return the AST repo map JSON, optionally trimmed to a token budget."""
    repo = session.get(Repo, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repo '{repo_id}' not found.")
    raw_map = json.loads(repo.repo_map_json or "{}")
    if max_tokens is not None:
        trimmed_map, tokens, was_trimmed = trim_repo_map_to_budget(
            raw_map, max_tokens, priority_modules=priority
        )
        return RepoMapResponse(
            repo_id=repo.id,
            estimated_tokens=tokens,
            trimmed=was_trimmed,
            repo_map=trimmed_map,
        )
    return RepoMapResponse(
        repo_id=repo.id,
        estimated_tokens=estimate_tokens(raw_map),
        trimmed=False,
        repo_map=raw_map,
    )
