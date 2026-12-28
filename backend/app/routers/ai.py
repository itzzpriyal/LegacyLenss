from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.models import LLMUsageLog, Project, ProjectStatus, RiskLevel, SourceFile, User
from app.schemas import (
    AIRecommendationRequest,
    ChatRequest,
    ChatResponse,
    StructuredRecommendationResponse,
)
from app.services.ai_service import (
    chat_with_repository,
    generate_file_recommendation,
    generate_roadmap_narrative,
    generate_structured_recommendations,
)
from app.services.llm_eval import run_llm_evaluation
from app.services.roadmap_engine import generate_roadmap

router = APIRouter()


@router.post("/{project_id}/recommendations")
def generate_recommendations(
    project_id: str,
    body: AIRecommendationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Generate AI recommendations for high/critical risk files in a project."""
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if project.user_id and project.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not found")
    if project.status != ProjectStatus.COMPLETE:
        raise HTTPException(status_code=400, detail="Analysis must complete before generating recommendations")

    high_risk_files = (
        db.query(SourceFile)
        .filter(
            SourceFile.project_id == project_id,
            SourceFile.risk_level.in_([RiskLevel.HIGH, RiskLevel.CRITICAL]),
        )
        .order_by(SourceFile.risk_score.desc())
        .limit(20)
        .all()
    )
    if not high_risk_files:
        high_risk_files = (
            db.query(SourceFile)
            .filter(SourceFile.project_id == project_id)
            .order_by(SourceFile.risk_score.desc())
            .limit(5)
            .all()
        )

    api_key = body.api_key or ""
    updated = []
    for f in high_risk_files:
        rec = generate_file_recommendation(
            f, api_key=api_key, provider=body.provider, model=body.model or "",
            db=db, user_id=current_user.id,
        )
        f.ai_recommendation = rec
        db.add(f)
        updated.append({"file_id": f.id, "path": f.relative_path, "recommendation": rec})

    db.commit()
    return {"updated": len(updated), "recommendations": updated}


@router.post("/{project_id}/files/{file_id}/structured-recommendations", response_model=StructuredRecommendationResponse)
def get_structured_file_recommendations(
    project_id: str,
    file_id: str,
    body: AIRecommendationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if project.user_id and project.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not found")
    sf = db.query(SourceFile).filter(SourceFile.id == file_id, SourceFile.project_id == project_id).first()
    if not sf:
        raise HTTPException(status_code=404, detail="File not found")

    return generate_structured_recommendations(
        sf, api_key=body.api_key or "", provider=body.provider, model=body.model or "",
        db=db, user_id=current_user.id,
    )


@router.post("/{project_id}/roadmap-narrative")
def generate_narrative(
    project_id: str,
    body: AIRecommendationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if project.user_id and project.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not found")

    files = db.query(SourceFile).filter(SourceFile.project_id == project_id).all()
    phases = generate_roadmap(files)
    narrative = generate_roadmap_narrative(project, phases, api_key=body.api_key or "", provider=body.provider, db=db)
    return {"narrative": narrative}


@router.post("/{project_id}/chat", response_model=ChatResponse)
def chat_repository(
    project_id: str,
    body: ChatRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Conversational AI repository assistant backed by RAG + metric tool calling."""
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if project.user_id and project.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not found")

    return chat_with_repository(
        db=db,
        project=project,
        question=body.question,
        history=[{"role": m.role, "content": m.content} for m in body.history],
        api_key=body.api_key or "",
        provider=body.provider,
        model=body.model or "",
        user_id=current_user.id,
    )


@router.get("/{project_id}/ai-usage")
def get_project_ai_usage(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if project.user_id and project.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not found")

    logs = db.query(LLMUsageLog).filter(LLMUsageLog.project_id == project_id).all()
    return {
        "total_calls": len(logs),
        "cached_calls": sum(1 for l in logs if l.cached),
        "total_tokens": sum(l.total_tokens for l in logs),
        "total_cost_usd": round(sum(l.estimated_cost_usd for l in logs), 6),
        "avg_latency_ms": round(sum(l.latency_ms for l in logs) / len(logs), 2) if logs else 0.0,
    }


@router.post("/ai/evaluate")
def evaluate_llm_pipeline(
    provider: str = "openai",
    api_key: str = "",
    current_user: User = Depends(get_current_user),
):
    """Run the reproducible LLM evaluation suite on the golden benchmark dataset."""
    return run_llm_evaluation(api_key=api_key, provider=provider)
