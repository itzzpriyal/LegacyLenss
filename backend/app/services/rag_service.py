"""
RAG Service — Vector indexing and semantic retrieval over repository analysis artifacts.

Uses a deterministic 128-dimensional L2-normalized n-gram/token hash embedding
for zero-dependency local/CI operation (works identically on SQLite and PostgreSQL),
and supports cosine-similarity retrieval over ProjectEmbedding records.
"""
import hashlib
import math
import re
from typing import Any, Dict, List
from sqlalchemy.orm import Session

from app.models.models import Project, ProjectEmbedding, SourceFile


EMBED_DIM = 128
_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")


def compute_embedding(text: str) -> List[float]:
    """Compute a deterministic L2-normalized 128-dim embedding vector for text."""
    vec = [0.0] * EMBED_DIM
    tokens = _TOKEN_RE.findall(text.lower())
    if not tokens:
        return vec

    for i, tok in enumerate(tokens):
        # Unigram + bigram features
        features = [tok]
        if i + 1 < len(tokens):
            features.append(f"{tok}_{tokens[i + 1]}")
        for feat in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % EMBED_DIM
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [round(v / norm, 6) for v in vec]
    return vec


def cosine_similarity(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b))


def build_project_index(db: Session, project: Project, files: List[SourceFile]) -> int:
    """Index project overview, file metrics, security findings, and debt items."""
    db.query(ProjectEmbedding).filter(ProjectEmbedding.project_id == project.id).delete()

    chunks: List[ProjectEmbedding] = []

    overview_text = (
        f"Project {project.name}: {project.total_files} files, "
        f"avg_risk={project.avg_risk_score:.1f}, security_score={project.overall_security_score:.1f}, "
        f"debt_score={project.overall_debt_score:.1f}, readiness={project.migration_readiness_score:.1f}."
    )
    chunks.append(ProjectEmbedding(
        project_id=project.id,
        file_id=None,
        chunk_type="project_overview",
        content=overview_text,
        embedding=compute_embedding(overview_text),
    ))

    for sf in files:
        factors = ", ".join(sf.risk_factors or [])
        summary = (
            f"File {sf.relative_path} ({sf.language}): LOC={sf.loc}, "
            f"cyclomatic_complexity={sf.cyclomatic_complexity:.1f}, "
            f"cognitive_complexity={sf.cognitive_complexity:.1f}, "
            f"risk_score={sf.risk_score:.1f} ({sf.risk_level.value if sf.risk_level else 'Low'}), "
            f"security_score={sf.security_score:.1f}, cohesion={sf.cohesion_score:.2f}. "
            f"Factors: {factors or 'None'}."
        )
        chunks.append(ProjectEmbedding(
            project_id=project.id,
            file_id=sf.id,
            chunk_type="file_summary",
            content=summary,
            embedding=compute_embedding(summary),
        ))

        if sf.security_findings:
            sec_lines = [
                f"{f.severity.upper()} {f.finding_type} ({f.cwe_id or 'CWE'}) at line {f.line_number}: {f.description}"
                for f in sf.security_findings[:10]
            ]
            sec_text = f"Security findings in {sf.relative_path}: " + "; ".join(sec_lines)
            chunks.append(ProjectEmbedding(
                project_id=project.id,
                file_id=sf.id,
                chunk_type="security",
                content=sec_text,
                embedding=compute_embedding(sec_text),
            ))

        if sf.debt_items:
            debt_lines = [f"{d.category} ({d.severity}): {d.description}" for d in sf.debt_items[:10]]
            debt_text = f"Technical debt in {sf.relative_path}: " + "; ".join(debt_lines)
            chunks.append(ProjectEmbedding(
                project_id=project.id,
                file_id=sf.id,
                chunk_type="debt",
                content=debt_text,
                embedding=compute_embedding(debt_text),
            ))

    db.add_all(chunks)
    db.commit()
    return len(chunks)


def retrieve_context(
    db: Session,
    project_id: str,
    query: str,
    top_k: int = 6,
) -> List[Dict[str, Any]]:
    """Retrieve top-K semantically similar analysis artifacts for a query."""
    q_vec = compute_embedding(query)
    rows = db.query(ProjectEmbedding).filter(ProjectEmbedding.project_id == project_id).all()
    scored = []
    for row in rows:
        sim = cosine_similarity(q_vec, row.embedding or [])
        # Small lexical boost for exact filename/keyword matches
        q_terms = set(_TOKEN_RE.findall(query.lower()))
        c_lower = row.content.lower()
        lexical = sum(0.05 for t in q_terms if len(t) > 2 and t in c_lower)
        scored.append((sim + lexical, row))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [
        {
            "chunk_id": row.id,
            "file_id": row.file_id,
            "chunk_type": row.chunk_type,
            "score": round(score, 4),
            "content": row.content,
        }
        for score, row in scored[:top_k]
    ]
