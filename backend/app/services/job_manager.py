"""
Job Manager & Cache — Redis-backed caching + distributed task queue abstraction
with bounded ThreadPoolExecutor fallback, idempotency, retries with exponential backoff,
cancellation, and persistent AnalysisJob tracking.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import logging
import time
from typing import Any, Optional
import uuid

from app.config import settings
from app.database import SessionLocal
from app.models.models import AnalysisJob, Project, ProjectStatus
from app.services.analysis_service import run_analysis
from app.services.observability import (
    ACTIVE_ANALYSIS_JOBS,
    ANALYSIS_DURATION_SECONDS,
    CACHE_HITS_TOTAL,
    CACHE_MISSES_TOTAL,
)

logger = logging.getLogger(__name__)

_executor = ThreadPoolExecutor(max_workers=settings.MAX_ANALYSIS_CONCURRENCY)
_local_cache: dict[str, tuple[float, str]] = {}


def _get_redis():
    try:
        import redis
        client = redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=0.5, decode_responses=True)
        client.ping()
        return client
    except Exception:
        return None


def cache_get(key: str) -> Optional[Any]:
    r = _get_redis()
    if r is not None:
        val = r.get(key)
        if val is not None:
            CACHE_HITS_TOTAL.inc()
            return json.loads(val)
        CACHE_MISSES_TOTAL.inc()
        return None

    entry = _local_cache.get(key)
    if entry and entry[0] > time.time():
        CACHE_HITS_TOTAL.inc()
        return json.loads(entry[1])
    CACHE_MISSES_TOTAL.inc()
    return None


def cache_set(key: str, value: Any, ttl_seconds: int = 300) -> None:
    raw = json.dumps(value, default=str)
    r = _get_redis()
    if r is not None:
        r.setex(key, ttl_seconds, raw)
        return
    _local_cache[key] = (time.time() + ttl_seconds, raw)


def enqueue_analysis_job(
    project_id: str,
    workspace_path: str,
    idempotency_key: Optional[str] = None,
    priority: int = 5,
) -> str:
    """Create a persistent AnalysisJob (idempotent) and submit to worker pool."""
    db = SessionLocal()
    try:
        if idempotency_key:
            existing = db.query(AnalysisJob).filter(AnalysisJob.idempotency_key == idempotency_key).first()
            if existing:
                return existing.id

        job = AnalysisJob(
            id=str(uuid.uuid4()),
            project_id=project_id,
            idempotency_key=idempotency_key,
            status="pending",
            stage="queued",
            progress_pct=0,
            priority=priority,
        )
        db.add(job)
        db.commit()
        job_id = job.id
    finally:
        db.close()

    _executor.submit(_execute_with_retries, job_id, project_id, workspace_path)
    return job_id


def _execute_with_retries(job_id: str, project_id: str, workspace_path: str) -> None:
    db = SessionLocal()
    ACTIVE_ANALYSIS_JOBS.inc()
    t0 = time.perf_counter()
    try:
        job = db.query(AnalysisJob).filter(AnalysisJob.id == job_id).first()
        if not job:
            return
        job.status = "running"
        job.started_at = datetime.utcnow()
        db.commit()

        while job.retries <= job.max_retries:
            proj = db.query(Project).filter(Project.id == project_id).first()
            if not proj or proj.cancelled:
                job.status = "cancelled"
                job.stage = "cancelled"
                job.finished_at = datetime.utcnow()
                db.commit()
                return

            run_analysis(project_id, workspace_path, db)
            db.refresh(proj)

            if proj.status == ProjectStatus.COMPLETE:
                job.status = "complete"
                job.stage = "complete"
                job.progress_pct = 100
                job.finished_at = datetime.utcnow()
                db.commit()
                ANALYSIS_DURATION_SECONDS.labels("complete").observe(time.perf_counter() - t0)
                return

            if proj.status == ProjectStatus.CANCELLED:
                job.status = "cancelled"
                job.finished_at = datetime.utcnow()
                db.commit()
                return

            job.retries += 1
            job.error_message = proj.error_message
            db.commit()
            if job.retries > job.max_retries:
                job.status = "failed"
                job.finished_at = datetime.utcnow()
                db.commit()
                ANALYSIS_DURATION_SECONDS.labels("failed").observe(time.perf_counter() - t0)
                return
            backoff = min(8.0, 2.0 ** (job.retries - 1))
            time.sleep(backoff)
    except Exception as exc:
        logger.error(f"Job {job_id} crashed: {exc}", exc_info=True)
        ANALYSIS_DURATION_SECONDS.labels("failed").observe(time.perf_counter() - t0)
    finally:
        ACTIVE_ANALYSIS_JOBS.dec()
        db.close()


def cancel_project_jobs(db, project_id: str) -> bool:
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        return False
    proj.cancelled = True
    if proj.status not in (ProjectStatus.COMPLETE, ProjectStatus.FAILED):
        proj.status = ProjectStatus.CANCELLED
        proj.progress_stage = "Cancelled by user"
    jobs = db.query(AnalysisJob).filter(AnalysisJob.project_id == project_id).all()
    for j in jobs:
        if j.status in ("pending", "running"):
            j.status = "cancelled"
            j.finished_at = datetime.utcnow()
    db.commit()
    return True
