import io
import json
import zipfile
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user_optional
from app.models.models import Project, SourceFile, User
from app.services.ai_service import generate_executive_summary
from app.services.auth_service import decode_access_token
from app.services.export_service import generate_docx, generate_pdf
from app.services.roadmap_engine import generate_roadmap

router = APIRouter()


def _resolve_user(token_qp: str | None, current_user_dep, db: Session) -> User:
    if current_user_dep is not None:
        return current_user_dep
    if token_qp:
        payload = decode_access_token(token_qp)
        if payload:
            user = db.query(User).filter(User.id == payload.get("sub")).first()
            if user:
                return user
    raise HTTPException(status_code=401, detail="Not authenticated")


def _build_sarif(project: Project, files: list[SourceFile]) -> dict:
    """Build a SARIF 2.1.0 report compatible with GitHub Code Scanning."""
    level_map = {"critical": "error", "high": "error", "medium": "warning", "low": "note"}
    results = []
    for f in files:
        for sf in f.security_findings:
            results.append({
                "ruleId": sf.rule_id or sf.finding_type,
                "level": level_map.get(sf.severity, "warning"),
                "message": {"text": f"{sf.description} ({sf.cwe_id or 'CWE'})"},
                "locations": [{
                    "physicalLocation": {
                        "artifactLocation": {"uri": f.relative_path},
                        "region": {"startLine": sf.line_number or 1},
                    }
                }],
            })
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {
                "driver": {
                    "name": "LegacyLens",
                    "version": "2.0.0",
                    "informationUri": "https://github.com/itzzpriyal/LegacyLens",
                }
            },
            "results": results,
        }],
    }


@router.get("/{project_id}/export")
def export_report(
    project_id: str,
    format: str = Query(default="pdf", pattern="^(pdf|docx|json|sarif)$"),
    api_key: str = Query(default=""),
    provider: str = Query(default="openai"),
    token: str | None = Query(default=None),
    current_user: User | None = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """Export the project analysis report as PDF, DOCX, JSON, or SARIF 2.1.0."""
    user = _resolve_user(token, current_user if token is None else None, db)
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if project.user_id and project.user_id != user.id:
        raise HTTPException(status_code=403, detail="Not found")

    files = db.query(SourceFile).filter(SourceFile.project_id == project_id).all()
    if not files:
        raise HTTPException(status_code=400, detail="No files analyzed yet")

    if format == "sarif":
        sarif_bytes = json.dumps(_build_sarif(project, files), indent=2).encode("utf-8")
        return Response(
            content=sarif_bytes,
            media_type="application/sarif+json",
            headers={"Content-Disposition": f'attachment; filename="{project.name}.sarif.json"'},
        )

    if format == "json":
        payload = {
            "project": {
                "id": project.id,
                "name": project.name,
                "total_files": project.total_files,
                "avg_risk_score": project.avg_risk_score,
                "overall_security_score": project.overall_security_score,
                "overall_debt_score": project.overall_debt_score,
                "migration_readiness_score": project.migration_readiness_score,
                "quality_gate_passed": project.quality_gate_passed,
            },
            "files": [
                {
                    "relative_path": f.relative_path,
                    "language": f.language,
                    "loc": f.loc,
                    "cyclomatic_complexity": f.cyclomatic_complexity,
                    "cognitive_complexity": f.cognitive_complexity,
                    "risk_score": f.risk_score,
                    "risk_level": f.risk_level.value if f.risk_level else "Low",
                    "security_score": f.security_score,
                    "security_findings": [
                        {
                            "type": s.finding_type,
                            "severity": s.severity,
                            "description": s.description,
                            "line": s.line_number,
                            "cwe_id": s.cwe_id,
                        }
                        for s in f.security_findings
                    ],
                }
                for f in files
            ],
        }
        return Response(
            content=json.dumps(payload, indent=2).encode("utf-8"),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{project.name}_report.json"'},
        )

    top_risks = sorted(files, key=lambda f: f.risk_score, reverse=True)[:10]
    phases = generate_roadmap(files)
    executive_summary = generate_executive_summary(project, phases, top_risks, api_key, provider, db=db)
    phase_dicts = [p.model_dump() if hasattr(p, "model_dump") else p for p in phases]

    if format == "pdf":
        pdf_bytes = generate_pdf(project, files, phase_dicts, executive_summary)
        return StreamingResponse(
            io.BytesIO(pdf_bytes),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{project.name}_legacylens_report.pdf"'},
        )
    else:
        docx_bytes = generate_docx(project, files, phase_dicts, executive_summary)
        return StreamingResponse(
            io.BytesIO(docx_bytes),
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{project.name}_legacylens_report.docx"'},
        )


@router.get("/{project_id}/export/metadata")
def export_metadata(
    project_id: str,
    token: str | None = Query(default=None),
    current_user: User | None = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    user = _resolve_user(token, current_user if token is None else None, db)
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if project.user_id and project.user_id != user.id:
        raise HTTPException(status_code=403, detail="Not found")

    files = db.query(SourceFile).filter(SourceFile.project_id == project_id).all()
    if not files:
        raise HTTPException(status_code=400, detail="No files analyzed yet")

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "a", zipfile.ZIP_DEFLATED, False) as zf:
        for f in files:
            meta = {
                "file_id": f.id,
                "root_relative_location_path": f.relative_path,
                "language": f.language,
                "risk_score": f.risk_score,
                "risk_level": f.risk_level.value if f.risk_level else "Low",
            }
            zf.writestr(f"{f.relative_path}.metadata.json", json.dumps(meta, indent=2))

    return StreamingResponse(
        io.BytesIO(zip_buffer.getvalue()),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{project.name}_metadata.zip"'},
    )
