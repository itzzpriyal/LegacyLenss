"""
GitHub Integration Router — Webhook handler (HMAC-SHA256 verified) and PR comment formatter.
"""
import hashlib
import hmac
import json
import os
import shutil
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user
from app.models.models import Project, ProjectStatus, SourceFile, SourceType, User
from app.services.analysis_service import clone_github_repo
from app.services.job_manager import enqueue_analysis_job

router = APIRouter()


def verify_github_signature(payload: bytes, signature_header: str | None, secret: str) -> bool:
    if not secret:
        return True  # Unsigned mode only when secret is unset in local dev
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header)


def format_pr_comment(project: Project, files: list[SourceFile]) -> str:
    gate_badge = "PASSED" if project.quality_gate_passed else "FAILED"
    top_files = sorted(files, key=lambda f: f.risk_score, reverse=True)[:5]
    rows = "\n".join(
        f"| `{f.relative_path}` | {f.language} | {f.risk_score:.1f} ({f.risk_level.value if f.risk_level else 'Low'}) | {f.cyclomatic_complexity:.1f} | {f.security_score:.0f} |"
        for f in top_files
    )
    return (
        f"## LegacyLens Code Intelligence Report ({gate_badge})\n\n"
        f"- **Files Analyzed:** {project.total_files}\n"
        f"- **Avg Risk Score:** {project.avg_risk_score:.1f}/100\n"
        f"- **Security Score:** {project.overall_security_score:.1f}/100\n"
        f"- **Technical Debt:** {project.overall_debt_score:.1f}/100\n"
        f"- **Migration Readiness:** {project.migration_readiness_score:.1f}/100\n\n"
        f"### Top Risky Files\n"
        f"| File | Lang | Risk | CC | Security |\n"
        f"|---|---|---|---|---|\n"
        f"{rows}\n"
    )


@router.post("/webhook")
async def github_webhook(
    request: Request,
    x_github_event: str = Header(default="ping"),
    x_hub_signature_256: str | None = Header(default=None),
    x_github_delivery: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    """Receive GitHub push / pull_request webhooks and enqueue repository analysis."""
    raw_body = await request.body()
    if not verify_github_signature(raw_body, x_hub_signature_256, settings.GITHUB_WEBHOOK_SECRET):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")

    if x_github_event == "ping":
        return {"status": "pong"}

    payload = json.loads(raw_body.decode("utf-8") or "{}")
    repo_info = payload.get("repository", {})
    html_url = repo_info.get("html_url")
    if not html_url:
        raise HTTPException(status_code=400, detail="Missing repository.html_url in payload")

    branch = None
    commit_sha = None
    if x_github_event == "pull_request":
        pr = payload.get("pull_request", {})
        if payload.get("action") not in ("opened", "synchronize", "reopened"):
            return {"status": "ignored", "action": payload.get("action")}
        branch = pr.get("head", {}).get("ref")
        commit_sha = pr.get("head", {}).get("sha")
    elif x_github_event == "push":
        ref = payload.get("ref", "")
        branch = ref.removeprefix("refs/heads/") if ref.startswith("refs/heads/") else None
        commit_sha = payload.get("after")

    project_id = str(uuid.uuid4())
    workspace = os.path.join(settings.WORKSPACE_DIR, project_id)
    try:
        repo_path, cloned_sha = clone_github_repo(html_url, workspace, branch=branch)
    except Exception as e:
        shutil.rmtree(workspace, ignore_errors=True)
        raise HTTPException(status_code=400, detail=f"Webhook clone failed: {e}")

    project = Project(
        id=project_id,
        name=f"{repo_info.get('name', 'repo')} ({branch or 'default'})",
        source_type=SourceType.GITHUB,
        source_url=html_url,
        branch=branch,
        commit_sha=commit_sha or cloned_sha,
        workspace_path=repo_path,
        status=ProjectStatus.PENDING,
        progress_pct=5,
        progress_stage="Webhook queued",
    )
    db.add(project)
    db.commit()

    idem_key = f"gh-webhook:{x_github_delivery}" if x_github_delivery else None
    job_id = enqueue_analysis_job(project_id, repo_path, idempotency_key=idem_key)
    return {"status": "queued", "project_id": project_id, "job_id": job_id}


@router.get("/pr-comment/{project_id}")
def get_pr_comment_preview(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if project.user_id and project.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not found")
    files = db.query(SourceFile).filter(SourceFile.project_id == project_id).all()
    return {"markdown": format_pr_comment(project, files)}
