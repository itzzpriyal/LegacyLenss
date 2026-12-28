import asyncio
import json
import os
import shutil
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal, get_db
from app.dependencies import get_current_user, get_current_user_optional
from app.models.models import AnalysisJob, Project, ProjectStatus, SourceFile, SourceType, User
from app.schemas import PRComparisonOut, ProjectList, ProjectOut, QualityGateConfig
from app.services.analysis_service import (
    clone_github_repo,
    evaluate_quality_gates,
    extract_zip,
    validate_github_url,
)
from app.services.auth_service import decode_access_token, record_audit_log
from app.services.job_manager import cancel_project_jobs, enqueue_analysis_job

router = APIRouter()


def _workspace_path(project_id: str) -> str:
    return os.path.join(settings.WORKSPACE_DIR, project_id)


def _check_project_owner(project: Project, user: User):
    if project.user_id and project.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not found")


@router.get("", response_model=ProjectList)
def list_projects(
    limit: int = Query(default=50, le=200),
    offset: int = 0,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = db.query(Project).filter(Project.user_id == current_user.id).order_by(Project.created_at.desc())
    total = q.count()
    projects = q.offset(offset).limit(limit).all()
    return ProjectList(projects=projects, total=total)


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    _check_project_owner(project, current_user)
    return project


@router.post("/upload", response_model=ProjectOut)
async def upload_zip(
    request: Request,
    file: UploadFile = File(...),
    name: str = Form(default=""),
    base_project_id: Optional[str] = Form(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload a ZIP archive for analysis (with size, Zip-Slip & Zip-Bomb protection)."""
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="Only .zip files are supported")

    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    content = await file.read()
    if len(content) > max_bytes:
        raise HTTPException(status_code=413, detail=f"File exceeds {settings.MAX_UPLOAD_SIZE_MB} MB limit")

    project_id = str(uuid.uuid4())
    project_name = name or os.path.splitext(file.filename)[0]
    workspace = _workspace_path(project_id)
    os.makedirs(workspace, exist_ok=True)

    zip_path = os.path.join(workspace, "upload.zip")
    with open(zip_path, "wb") as f:
        f.write(content)

    try:
        extracted = extract_zip(zip_path, os.path.join(workspace, "src"))
    except Exception as e:
        shutil.rmtree(workspace, ignore_errors=True)
        raise HTTPException(status_code=400, detail=f"Failed to extract ZIP: {e}")

    project = Project(
        id=project_id,
        user_id=current_user.id,
        name=project_name,
        source_type=SourceType.ZIP,
        source_url=file.filename,
        base_project_id=base_project_id,
        workspace_path=extracted,
        status=ProjectStatus.PENDING,
        progress_pct=5,
        progress_stage="Queued for analysis",
    )
    db.add(project)
    db.commit()
    db.refresh(project)

    enqueue_analysis_job(project_id, extracted, idempotency_key=f"zip:{project_id}")
    record_audit_log(
        db, current_user.id, "project.upload", "project", project_id,
        request.client.host if request.client else None,
        {"filename": file.filename, "size_bytes": len(content)},
    )
    return project


@router.post("/github", response_model=ProjectOut)
async def clone_repo(
    request: Request,
    url: str = Form(...),
    name: str = Form(default=""),
    branch: Optional[str] = Form(default=None),
    github_token: Optional[str] = Form(default=None),
    base_project_id: Optional[str] = Form(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Clone a GitHub repository (public or authorized private) for analysis."""
    try:
        validate_github_url(url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    project_id = str(uuid.uuid4())
    clean_url = url.rstrip("/").removesuffix(".git")
    project_name = name or clean_url.split("/")[-1]
    workspace = _workspace_path(project_id)

    try:
        repo_path, commit_sha = clone_github_repo(url, workspace, branch=branch, github_token=github_token)
    except Exception as e:
        shutil.rmtree(workspace, ignore_errors=True)
        raise HTTPException(status_code=400, detail=f"Failed to clone repository: {e}")

    project = Project(
        id=project_id,
        user_id=current_user.id,
        name=project_name,
        source_type=SourceType.GITHUB,
        source_url=url,
        branch=branch,
        commit_sha=commit_sha,
        base_project_id=base_project_id,
        workspace_path=repo_path,
        status=ProjectStatus.PENDING,
        progress_pct=5,
        progress_stage="Queued for analysis",
    )
    db.add(project)
    db.commit()
    db.refresh(project)

    enqueue_analysis_job(project_id, repo_path, idempotency_key=f"gh:{project_id}")
    record_audit_log(
        db, current_user.id, "project.clone", "project", project_id,
        request.client.host if request.client else None,
        {"url": url, "branch": branch},
    )
    return project


@router.get("/{project_id}/events")
async def project_events(
    project_id: str,
    token: Optional[str] = Query(default=None),
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """Server-Sent Events (SSE) stream for real-time analysis progress."""
    user = current_user
    if user is None and token:
        payload = decode_access_token(token)
        if payload:
            user = db.query(User).filter(User.id == payload.get("sub")).first()
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")

    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    _check_project_owner(proj, user)

    async def event_stream():
        last_key = None
        for _ in range(180):
            s = SessionLocal()
            try:
                p = s.query(Project).filter(Project.id == project_id).first()
                if not p:
                    break
                key = (p.status.value, p.progress_pct, p.progress_stage)
                if key != last_key:
                    last_key = key
                    payload = json.dumps({
                        "project_id": p.id,
                        "status": p.status.value,
                        "progress_pct": p.progress_pct,
                        "progress_stage": p.progress_stage,
                        "total_files": p.total_files,
                        "error_message": p.error_message,
                    })
                    yield f"data: {payload}\n\n"
                if p.status in (ProjectStatus.COMPLETE, ProjectStatus.FAILED, ProjectStatus.CANCELLED):
                    break
            finally:
                s.close()
            await asyncio.sleep(0.8)

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.post("/{project_id}/cancel")
def cancel_project(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    _check_project_owner(project, current_user)
    cancel_project_jobs(db, project_id)
    return {"status": "cancelled", "project_id": project_id}


@router.get("/{project_id}/jobs")
def list_project_jobs(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    _check_project_owner(project, current_user)
    jobs = db.query(AnalysisJob).filter(AnalysisJob.project_id == project_id).order_by(AnalysisJob.created_at.desc()).all()
    return {
        "jobs": [
            {
                "id": j.id,
                "status": j.status,
                "stage": j.stage,
                "progress_pct": j.progress_pct,
                "retries": j.retries,
                "error_message": j.error_message,
                "started_at": j.started_at,
                "finished_at": j.finished_at,
            }
            for j in jobs
        ]
    }


@router.post("/{project_id}/quality-gates")
def run_quality_gates(
    project_id: str,
    cfg: QualityGateConfig,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    _check_project_owner(project, current_user)
    files = db.query(SourceFile).filter(SourceFile.project_id == project_id).all()
    passed, report = evaluate_quality_gates(
        project.avg_risk_score,
        project.overall_security_score,
        project.overall_debt_score,
        files,
        max_avg_risk=cfg.max_avg_risk_score,
        min_security=cfg.min_security_score,
        max_critical=cfg.max_critical_findings,
        max_debt=cfg.max_debt_score,
    )
    project.quality_gate_passed = passed
    project.quality_gate_report = report
    db.commit()
    return report


@router.get("/{project_id}/compare/{base_project_id}", response_model=PRComparisonOut)
def compare_projects(
    project_id: str,
    base_project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Compare code quality, risk, security, and file-level deltas between two analyses."""
    head = db.query(Project).filter(Project.id == project_id).first()
    base = db.query(Project).filter(Project.id == base_project_id).first()
    if not head or not base:
        raise HTTPException(status_code=404, detail="Project not found")
    _check_project_owner(head, current_user)
    _check_project_owner(base, current_user)

    head_files = {f.relative_path: f for f in db.query(SourceFile).filter(SourceFile.project_id == head.id).all()}
    base_files = {f.relative_path: f for f in db.query(SourceFile).filter(SourceFile.project_id == base.id).all()}

    added = sorted(set(head_files) - set(base_files))
    removed = sorted(set(base_files) - set(head_files))
    worsened = []
    improved = []

    for path in sorted(set(head_files) & set(base_files)):
        delta = round(head_files[path].risk_score - base_files[path].risk_score, 2)
        if delta > 1.0:
            worsened.append({"path": path, "base_risk": base_files[path].risk_score, "head_risk": head_files[path].risk_score, "delta": delta})
        elif delta < -1.0:
            improved.append({"path": path, "base_risk": base_files[path].risk_score, "head_risk": head_files[path].risk_score, "delta": delta})

    return PRComparisonOut(
        head_project_id=head.id,
        base_project_id=base.id,
        risk_delta=round(head.avg_risk_score - base.avg_risk_score, 2),
        debt_delta=round(head.overall_debt_score - base.overall_debt_score, 2),
        security_delta=round(head.overall_security_score - base.overall_security_score, 2),
        readiness_delta=round(head.migration_readiness_score - base.migration_readiness_score, 2),
        added_files=added,
        removed_files=removed,
        worsened_files=worsened[:20],
        improved_files=improved[:20],
    )


@router.delete("/{project_id}")
def delete_project(
    project_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    _check_project_owner(project, current_user)

    ws = _workspace_path(project_id)
    if os.path.exists(ws):
        shutil.rmtree(ws, ignore_errors=True)

    db.delete(project)
    db.commit()
    record_audit_log(
        db, current_user.id, "project.delete", "project", project_id,
        request.client.host if request.client else None,
    )
    return {"deleted": project_id}
