"""
Analysis Service — orchestrates the full multi-language static analysis pipeline.

Pipeline:
  1. Secure ingestion (Zip-Slip & Zip-Bomb protected ZIP, SSRF-protected GitHub clone)
  2. Walk workspace, collect .py, .java, .js, .jsx, .ts, .tsx files
  3. Concurrent Tree-sitter AST parsing across worker threads
  4. Token-normalized & line-based duplicate code detection
  5. Security scanning (built-in multi-language rules + optional Semgrep CLI)
  6. Import resolution, coupling (Ca/Ce) & Tarjan SCC circular dependency detection
  7. Deterministic risk scoring & technical debt persistence
  8. Quality gate evaluation, RAG chunk indexing & project score aggregation
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import logging
import os
import re
import zipfile
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.config import settings
from app.models.models import (
    Dependency,
    Project,
    ProjectStatus,
    SourceFile,
)
from app.services.debt_engine import compute_debt_score, detect_and_store_debt, flag_circular_deps
from app.services.parsers import get_parser, supported_extensions
from app.services.risk_engine import compute_migration_readiness, compute_risk_score
from app.services.security_engine import (
    compute_file_security_score,
    compute_security_score,
    run_semgrep_scan,
    scan_file_security,
    store_security_findings,
)

logger = logging.getLogger(__name__)

_GITHUB_URL_RE = re.compile(
    r"^https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:\.git)?(?:/tree/[A-Za-z0-9_./-]+)?/?$"
)


# ── Secure Ingestion Helpers ──────────────────────────────────────────────────

def extract_zip(zip_path: str, dest_dir: str) -> str:
    """
    Safely extract ZIP archive with Zip-Slip (path traversal) and Zip-Bomb protection.
    Returns the root extracted directory.
    """
    os.makedirs(dest_dir, exist_ok=True)
    real_dest = os.path.realpath(dest_dir)
    max_total_bytes = settings.MAX_EXTRACTED_SIZE_MB * 1024 * 1024
    max_files = settings.MAX_EXTRACTED_FILES
    total_size = 0

    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > max_files:
            raise ValueError(f"Archive exceeds maximum allowed file count ({max_files})")

        for info in infos:
            # Skip symlinks (external_attr upper bits 0120000)
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                continue

            target_path = os.path.realpath(os.path.join(real_dest, info.filename))
            if not (target_path == real_dest or target_path.startswith(real_dest + os.sep)):
                raise ValueError(f"Blocked unsafe archive path traversal: {info.filename}")

            total_size += info.file_size
            if total_size > max_total_bytes:
                raise ValueError(
                    f"Extracted archive size exceeds {settings.MAX_EXTRACTED_SIZE_MB} MB limit"
                )

        zf.extractall(real_dest)

    entries = os.listdir(real_dest)
    if len(entries) == 1 and os.path.isdir(os.path.join(real_dest, entries[0])):
        return os.path.join(real_dest, entries[0])
    return real_dest


def validate_github_url(url: str) -> str:
    """Strict SSRF-safe validation for GitHub repository URLs."""
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme != "https" or parsed.netloc.lower() != "github.com":
        raise ValueError("Only https://github.com/<owner>/<repo> URLs are permitted")
    if parsed.username or parsed.password or parsed.port:
        raise ValueError("URL credentials and custom ports are not allowed")
    if not _GITHUB_URL_RE.match(cleaned):
        raise ValueError("Invalid GitHub repository URL format")
    return cleaned


def clone_github_repo(
    url: str,
    dest_dir: str,
    branch: Optional[str] = None,
    github_token: Optional[str] = None,
) -> Tuple[str, Optional[str]]:
    """
    Clone a GitHub repo (public or authorized private with token) and return (workspace_path, commit_sha).
    """
    import git

    url = validate_github_url(url)
    os.makedirs(dest_dir, exist_ok=True)

    sub_dir = ""
    url_branch = None
    if "/tree/" in url:
        parts = url.split("/tree/", 1)
        url = parts[0]
        path_parts = parts[1].split("/")
        url_branch = path_parts[0]
        if len(path_parts) > 1:
            sub_dir = "/".join(path_parts[1:])

    effective_branch = branch or url_branch
    clone_url = url
    token = github_token or settings.GITHUB_TOKEN
    if token:
        clone_url = url.replace("https://github.com/", f"https://x-access-token:{token}@github.com/", 1)

    kwargs = {"depth": 1}
    if effective_branch:
        kwargs["branch"] = effective_branch

    repo = git.Repo.clone_from(clone_url, dest_dir, **kwargs)
    commit_sha = repo.head.commit.hexsha if repo.head.is_valid() else None

    target_dir = os.path.join(dest_dir, sub_dir) if sub_dir else dest_dir
    real_dest = os.path.realpath(dest_dir)
    real_target = os.path.realpath(target_dir)
    if not (real_target == real_dest or real_target.startswith(real_dest + os.sep)):
        raise ValueError("Invalid subdirectory path in repository URL")

    return real_target, commit_sha


def collect_source_files(root: str) -> List[str]:
    """Walk directory and collect all supported language source files."""
    supported = supported_extensions()
    found: List[str] = []
    skip_dirs = {
        "node_modules", "__pycache__", "target", "build", "dist",
        ".git", "venv", ".venv", "env", ".next", "coverage",
    }
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d for d in dirnames
            if not d.startswith(".") and d not in skip_dirs
        ]
        for fname in filenames:
            ext = os.path.splitext(fname)[1].lower()
            if ext in supported:
                found.append(os.path.join(dirpath, fname))
    return sorted(found)


# ── Duplicate Code Detection ──────────────────────────────────────────────────

def detect_duplicates(
    file_paths: List[str],
    token_hashes_by_file: Optional[Dict[str, List[str]]] = None,
) -> Set[str]:
    """
    Hybrid token-structural + normalized-line sliding window duplicate detection.
    Files sharing >= 2 identical 8-line blocks (or >= 2 normalized token blocks)
    with any other file are flagged.
    """
    WINDOW = 8
    hash_to_files: Dict[str, Set[str]] = {}

    if token_hashes_by_file:
        for fp, hashes in token_hashes_by_file.items():
            for h in hashes:
                hash_to_files.setdefault(h, set()).add(fp)

    for fp in file_paths:
        try:
            with open(fp, "r", encoding="utf-8", errors="replace") as f:
                lines = [
                    l.strip() for l in f
                    if l.strip() and not l.strip().startswith(("#", "//", "/*", "*"))
                ]
            for i in range(len(lines) - WINDOW + 1):
                block = "\n".join(lines[i:i + WINDOW])
                h = hashlib.md5(block.encode()).hexdigest()
                hash_to_files.setdefault(h, set()).add(fp)
        except Exception:
            pass

    duplicated_counts: Dict[str, int] = {}
    for fps in hash_to_files.values():
        if len(fps) > 1:
            for fp in fps:
                duplicated_counts[fp] = duplicated_counts.get(fp, 0) + 1

    return {fp for fp, cnt in duplicated_counts.items() if cnt >= 2}


# ── Circular Dependency Detection ─────────────────────────────────────────────

def detect_circular_deps(edges: Dict[str, List[str]]) -> Set[str]:
    """Tarjan's SCC algorithm to find files involved in circular dependencies."""
    index_counter = [0]
    stack: List[str] = []
    lowlinks: Dict[str, int] = {}
    index: Dict[str, int] = {}
    on_stack: Dict[str, bool] = {}
    sccs: List[List[str]] = []

    def strongconnect(v: str):
        index[v] = index_counter[0]
        lowlinks[v] = index_counter[0]
        index_counter[0] += 1
        stack.append(v)
        on_stack[v] = True

        for w in edges.get(v, []):
            if w not in index:
                strongconnect(w)
                lowlinks[v] = min(lowlinks[v], lowlinks.get(w, lowlinks[v]))
            elif on_stack.get(w, False):
                lowlinks[v] = min(lowlinks[v], index[w])

        if lowlinks[v] == index[v]:
            scc = []
            while True:
                w = stack.pop()
                on_stack[w] = False
                scc.append(w)
                if w == v:
                    break
            sccs.append(scc)

    for v in list(edges.keys()):
        if v not in index:
            try:
                strongconnect(v)
            except RecursionError:
                pass

    circular: Set[str] = set()
    for scc in sccs:
        if len(scc) > 1:
            circular.update(scc)
    return circular


# ── Progress & Quality Gates ──────────────────────────────────────────────────

def _update_progress(db: Session, project: Project, pct: int, stage: str, status: Optional[ProjectStatus] = None) -> None:
    if status:
        project.status = status
    project.progress_pct = pct
    project.progress_stage = stage
    db.commit()


def evaluate_quality_gates(
    avg_risk: float,
    security_score: float,
    debt_score: float,
    files: List[SourceFile],
    max_avg_risk: float = 65.0,
    min_security: float = 70.0,
    max_critical: int = 0,
    max_debt: float = 60.0,
) -> Tuple[bool, Dict]:
    critical_count = sum(
        1 for f in files for sf in f.security_findings if sf.severity == "critical"
    )
    checks = [
        {"gate": "avg_risk_score", "threshold": f"<= {max_avg_risk}", "actual": round(avg_risk, 2), "passed": avg_risk <= max_avg_risk},
        {"gate": "security_score", "threshold": f">= {min_security}", "actual": round(security_score, 2), "passed": security_score >= min_security},
        {"gate": "critical_findings", "threshold": f"<= {max_critical}", "actual": critical_count, "passed": critical_count <= max_critical},
        {"gate": "debt_score", "threshold": f"<= {max_debt}", "actual": round(debt_score, 2), "passed": debt_score <= max_debt},
    ]
    passed = all(c["passed"] for c in checks)
    return passed, {"passed": passed, "checks": checks}


def _parse_and_scan_one(fp: str, workspace_path: str):
    ext = os.path.splitext(fp)[1].lower()
    parser = get_parser(ext)
    if not parser:
        return None
    fv = parser.parse(fp, workspace_path)
    rel_path = os.path.relpath(fp, workspace_path).replace("\\", "/")
    try:
        with open(fp, "r", encoding="utf-8", errors="replace") as f:
            source = f.read()
        file_hash = hashlib.sha256(source.encode("utf-8", errors="replace")).hexdigest()[:16]
        sec_findings = scan_file_security(fp, source)
    except Exception:
        file_hash = ""
        sec_findings = []
    return fp, rel_path, fv, file_hash, sec_findings


# ── Main Analysis Pipeline ────────────────────────────────────────────────────

def run_analysis(project_id: str, workspace_path: str, db: Session) -> None:
    """Run the complete analysis pipeline for a project."""
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        return

    try:
        _update_progress(db, project, 10, "Collecting source files", ProjectStatus.INGESTING)
        file_paths = collect_source_files(workspace_path)
        logger.info(f"Found {len(file_paths)} source files in {workspace_path}")

        db.refresh(project)
        if project.cancelled:
            _update_progress(db, project, 0, "Cancelled", ProjectStatus.CANCELLED)
            return

        _update_progress(db, project, 25, f"Parsing {len(file_paths)} files with Tree-sitter", ProjectStatus.ANALYZING)

        # Concurrent parsing & security scanning
        parsed_results = []
        token_hashes_by_file: Dict[str, List[str]] = {}
        with ThreadPoolExecutor(max_workers=settings.MAX_ANALYSIS_CONCURRENCY) as pool:
            futures = [pool.submit(_parse_and_scan_one, fp, workspace_path) for fp in file_paths]
            for fut in as_completed(futures):
                res = fut.result()
                if res is not None:
                    fp, rel_path, fv, file_hash, sec_findings = res
                    parsed_results.append((fp, rel_path, fv, file_hash, sec_findings))
                    if fv.token_hashes:
                        token_hashes_by_file[fp] = fv.token_hashes

        _update_progress(db, project, 45, "Detecting structural & token duplicates")
        duplicated_files = detect_duplicates(file_paths, token_hashes_by_file)

        _update_progress(db, project, 55, "Running security & Semgrep rules")
        semgrep_findings_by_rel = run_semgrep_scan(workspace_path)

        path_to_file: Dict[str, SourceFile] = {}
        for fp, rel_path, fv, file_hash, sec_findings in parsed_results:
            extra_semgrep = semgrep_findings_by_rel.get(rel_path, [])
            combined_sec = sec_findings + extra_semgrep
            sec_score = compute_file_security_score(combined_sec)

            sf = SourceFile(
                project_id=project_id,
                relative_path=rel_path,
                language=fv.language,
                file_hash=file_hash,
                loc=fv.loc,
                file_size_bytes=fv.file_size_bytes,
                num_classes=fv.num_classes,
                num_functions=fv.num_functions,
                cyclomatic_complexity=fv.cyclomatic_complexity,
                cognitive_complexity=fv.cognitive_complexity,
                max_nesting_depth=fv.max_nesting_depth,
                import_count=fv.import_count,
                internal_dep_count=fv.internal_dep_count,
                external_dep_count=fv.external_dep_count,
                cohesion_score=fv.cohesion_score,
                unused_imports_count=len(fv.unused_imports),
                dead_code_count=len(fv.dead_code),
                has_duplicate_code=(fp in duplicated_files),
                has_hardcoded_secrets=fv.has_hardcoded_secrets,
                has_hardcoded_api_keys=fv.has_hardcoded_api_keys,
                has_god_class=fv.has_god_class,
                has_long_methods=fv.has_long_methods,
                feature_vector=fv.to_dict(),
                security_score=sec_score,
            )
            db.add(sf)
            db.flush()
            store_security_findings(db, sf, combined_sec)
            path_to_file[fp] = sf

        db.commit()
        for sf in path_to_file.values():
            db.refresh(sf)

        _update_progress(db, project, 70, "Resolving module dependencies & coupling")
        path_index: Dict[str, SourceFile] = {}
        for fp, sf in path_to_file.items():
            path_index[fp] = sf
            rel = sf.relative_path
            path_index[rel] = sf
            no_ext = os.path.splitext(rel)[0]
            path_index[no_ext] = sf
            path_index[no_ext.replace("/", ".")] = sf

        resolved_edges: Dict[str, List[str]] = {fp: [] for fp in file_paths}
        afferent_counts: Dict[str, int] = {sf.id: 0 for sf in path_to_file.values()}
        efferent_counts: Dict[str, int] = {sf.id: 0 for sf in path_to_file.values()}

        for fp, sf in path_to_file.items():
            fv_dict = sf.feature_vector or {}
            seen_targets: Set[str] = set()
            for imp in fv_dict.get("imports", []):
                target = _resolve_import(imp, fp, path_index, workspace_path)
                if target and target.id != sf.id and target.id not in seen_targets:
                    seen_targets.add(target.id)
                    db.add(Dependency(
                        project_id=project_id,
                        source_file_id=sf.id,
                        target_file_id=target.id,
                        dep_type="import",
                    ))
                    resolved_edges[fp].append(target.relative_path)
                    efferent_counts[sf.id] += 1
                    afferent_counts[target.id] += 1

        for sf in path_to_file.values():
            sf.coupling_efferent = efferent_counts.get(sf.id, 0)
            sf.coupling_afferent = afferent_counts.get(sf.id, 0)
        db.commit()

        # Circular dependency detection
        circular_paths = detect_circular_deps({
            sf.relative_path: resolved_edges.get(fp, [])
            for fp, sf in path_to_file.items()
        })
        circular_file_ids = [
            sf.id for fp, sf in path_to_file.items()
            if sf.relative_path in circular_paths
        ]
        if circular_file_ids:
            flag_circular_deps(db, project_id, circular_file_ids)
            for sf in path_to_file.values():
                db.refresh(sf)

        _update_progress(db, project, 85, "Computing risk scores & technical debt", ProjectStatus.SCORING)
        for sf in path_to_file.values():
            fv = _rebuild_fv(sf)
            score, level, factors = compute_risk_score(fv, has_circular_dep=sf.has_circular_dep)
            sf.risk_score = score
            sf.risk_level = level
            sf.risk_factors = factors
            db.add(sf)
            detect_and_store_debt(db, sf)
        db.commit()

        # Write per-file metadata JSON
        for fp, sf in path_to_file.items():
            try:
                with open(fp + ".metadata.json", "w", encoding="utf-8") as meta_f:
                    json.dump({
                        "file_id": sf.id,
                        "root_relative_location_path": sf.relative_path,
                        "language": sf.language,
                        "risk_score": sf.risk_score,
                        "risk_level": sf.risk_level.value if sf.risk_level else "Low",
                    }, meta_f, indent=2)
            except Exception:
                pass

        _update_progress(db, project, 95, "Building RAG index & quality gates")
        all_files = list(path_to_file.values())
        for sf in all_files:
            db.refresh(sf)

        project.total_files = len(all_files)
        project.avg_risk_score = (
            round(sum(f.risk_score for f in all_files) / len(all_files), 2)
            if all_files else 0.0
        )
        project.overall_security_score = compute_security_score(all_files)
        project.overall_debt_score = compute_debt_score(all_files)
        project.migration_readiness_score = compute_migration_readiness(
            project.avg_risk_score,
            project.overall_debt_score,
            project.overall_security_score,
        )
        gate_passed, gate_report = evaluate_quality_gates(
            project.avg_risk_score,
            project.overall_security_score,
            project.overall_debt_score,
            all_files,
        )
        project.quality_gate_passed = gate_passed
        project.quality_gate_report = gate_report

        try:
            from app.services.rag_service import build_project_index
            build_project_index(db, project, all_files)
        except Exception as rag_err:
            logger.warning(f"RAG indexing skipped: {rag_err}")

        _update_progress(db, project, 100, "Complete", ProjectStatus.COMPLETE)

    except Exception as e:
        logger.error(f"Analysis failed for project {project_id}: {e}", exc_info=True)
        project.status = ProjectStatus.FAILED
        project.progress_stage = "Failed"
        project.error_message = str(e)
        db.commit()


def _resolve_import(imp: str, current_file: str, path_index: Dict, workspace: str):
    """Try to resolve an import string (Python, Java, JS/TS) to a SourceFile in the index."""
    if imp in path_index:
        return path_index[imp]

    # Relative JS/TS import: ./utils or ../services/auth
    if imp.startswith("."):
        cur_rel_dir = os.path.dirname(os.path.relpath(current_file, workspace)).replace("\\", "/")
        joined = os.path.normpath(os.path.join(cur_rel_dir, imp)).replace("\\", "/")
        for ext in ("", ".ts", ".tsx", ".js", ".jsx", "/index.ts", "/index.tsx", "/index.js"):
            cand = joined + ext
            if cand in path_index:
                return path_index[cand]

    dotted = imp.lstrip(".").replace(".", "/")
    for ext in (".py", ".java", ".ts", ".tsx", ".js", ".jsx", ""):
        cand = dotted + ext
        if cand in path_index:
            return path_index[cand]
    return None


def _rebuild_fv(sf: SourceFile):
    """Reconstruct a lightweight FeatureVector from a SourceFile ORM object."""
    from app.services.parsers.base import FeatureVector
    fv = FeatureVector(file_path=sf.relative_path, language=sf.language)
    fv.loc = sf.loc
    fv.file_size_bytes = sf.file_size_bytes
    fv.num_classes = sf.num_classes
    fv.num_functions = sf.num_functions
    fv.cyclomatic_complexity = sf.cyclomatic_complexity
    fv.cognitive_complexity = sf.cognitive_complexity
    fv.max_nesting_depth = sf.max_nesting_depth
    fv.import_count = sf.import_count
    fv.internal_dep_count = sf.internal_dep_count
    fv.external_dep_count = sf.external_dep_count
    fv.has_duplicate_code = sf.has_duplicate_code
    fv.has_hardcoded_secrets = sf.has_hardcoded_secrets
    fv.has_hardcoded_api_keys = sf.has_hardcoded_api_keys
    fv.has_god_class = sf.has_god_class
    fv.has_long_methods = sf.has_long_methods
    fv_dict = sf.feature_vector or {}
    fv.long_method_names = fv_dict.get("long_method_names", [])
    fv.god_class_names = fv_dict.get("god_class_names", [])
    fv.imports = fv_dict.get("imports", [])
    return fv
