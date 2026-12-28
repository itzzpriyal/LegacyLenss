import os
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.models import Project, RiskLevel, SourceFile, User
from app.schemas import DashboardSummary, FileList, FileSourcePreview, RiskDistribution, SourceFileOut

router = APIRouter()


def _get_owned_project(project_id: str, user: User, db: Session) -> Project:
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if project.user_id and project.user_id != user.id:
        raise HTTPException(status_code=403, detail="Not found")
    return project


@router.get("/{project_id}/files", response_model=FileList)
def get_files(
    project_id: str,
    language: Optional[str] = None,
    risk_level: Optional[str] = None,
    search: Optional[str] = None,
    sort_by: str = "risk_score",
    order: str = "desc",
    limit: int = Query(default=100, le=500),
    offset: int = 0,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _get_owned_project(project_id, current_user, db)

    q = db.query(SourceFile).filter(SourceFile.project_id == project_id)
    if language:
        q = q.filter(SourceFile.language == language.lower())
    if risk_level:
        try:
            lvl = RiskLevel(risk_level)
            q = q.filter(SourceFile.risk_level == lvl)
        except ValueError:
            pass
    if search:
        q = q.filter(SourceFile.relative_path.ilike(f"%{search}%"))

    allowed_sorts = {
        "risk_score", "cyclomatic_complexity", "cognitive_complexity",
        "loc", "security_score", "debt_score", "relative_path",
    }
    col_name = sort_by if sort_by in allowed_sorts else "risk_score"
    sort_col = getattr(SourceFile, col_name)
    q = q.order_by(sort_col.desc() if order == "desc" else sort_col.asc())

    total = q.count()
    files = q.offset(offset).limit(limit).all()
    return FileList(files=files, total=total)


@router.get("/{project_id}/files/{file_id}", response_model=SourceFileOut)
def get_file(
    project_id: str,
    file_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _get_owned_project(project_id, current_user, db)
    f = db.query(SourceFile).filter(
        SourceFile.id == file_id,
        SourceFile.project_id == project_id,
    ).first()
    if not f:
        raise HTTPException(status_code=404, detail="File not found")
    return f


@router.get("/{project_id}/files/{file_id}/source", response_model=FileSourcePreview)
def get_file_source(
    project_id: str,
    file_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Safely return source code preview for an analyzed file within the project workspace."""
    project = _get_owned_project(project_id, current_user, db)
    sf = db.query(SourceFile).filter(
        SourceFile.id == file_id,
        SourceFile.project_id == project_id,
    ).first()
    if not sf:
        raise HTTPException(status_code=404, detail="File not found")
    if not project.workspace_path:
        raise HTTPException(status_code=404, detail="Workspace not available")

    real_ws = os.path.realpath(project.workspace_path)
    target = os.path.realpath(os.path.join(real_ws, sf.relative_path))
    if not target.startswith(real_ws + os.sep) or not os.path.isfile(target):
        raise HTTPException(status_code=404, detail="Source file not found on disk")

    with open(target, "r", encoding="utf-8", errors="replace") as f:
        lines = f.readlines()

    max_lines = 400
    truncated = len(lines) > max_lines
    content = "".join(lines[:max_lines])
    return FileSourcePreview(
        file_id=sf.id,
        relative_path=sf.relative_path,
        language=sf.language,
        content=content,
        total_lines=len(lines),
        truncated=truncated,
    )


@router.get("/{project_id}/dashboard", response_model=DashboardSummary)
def get_dashboard(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = _get_owned_project(project_id, current_user, db)
    files = db.query(SourceFile).filter(SourceFile.project_id == project_id).all()

    distribution = RiskDistribution(
        low=sum(1 for f in files if f.risk_level == RiskLevel.LOW),
        medium=sum(1 for f in files if f.risk_level == RiskLevel.MEDIUM),
        high=sum(1 for f in files if f.risk_level == RiskLevel.HIGH),
        critical=sum(1 for f in files if f.risk_level == RiskLevel.CRITICAL),
    )

    top_risky = sorted(files, key=lambda f: f.risk_score, reverse=True)[:10]
    top_debt = sorted(files, key=lambda f: f.debt_score, reverse=True)[:10]

    return DashboardSummary(
        project=project,
        risk_distribution=distribution,
        top_risky_files=top_risky,
        top_debt_files=top_debt,
    )
