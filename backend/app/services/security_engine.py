"""
Security Engine — multi-language static security scanner with CWE mappings
and optional Semgrep CLI integration.

Detects:
  - Hardcoded secrets / passwords / database credentials (CWE-798)
  - Hardcoded API keys & tokens (CWE-798)
  - SQL injection via string concatenation / interpolation (CWE-89)
  - Command injection (os.system, subprocess shell=True, Runtime.exec, child_process.exec) (CWE-78)
  - Unsafe deserialization (pickle, yaml.load, ObjectInputStream) (CWE-502)
  - Dynamic code execution (eval, exec, new Function) (CWE-95)
  - XSS sinks (dangerouslySetInnerHTML, innerHTML) (CWE-79)
  - Weak cryptography (MD5, SHA-1, ECB mode) & insecure randomness (CWE-327, CWE-338)
  - Disabled TLS/SSL certificate verification (CWE-295)
  - Overly permissive CORS & sensitive data logging (CWE-942, CWE-532)
"""
import json
import os
import re
import shutil
import subprocess
from typing import Dict, List, Tuple
from sqlalchemy.orm import Session
from app.models.models import SourceFile, SecurityFinding


# (regex, finding_type, severity, description, cwe_id, rule_id)
SECRET_PATTERNS = [
    (r'(?i)(password|passwd|pwd)\s*[:=]\s*["\'][^"\']{4,}["\']', "hardcoded_secret", "critical", "Hardcoded password", "CWE-798", "LL-SEC-001"),
    (r'(?i)(secret|private_key|secret_key|jwt_secret)\s*[:=]\s*["\'][^"\']{8,}["\']', "hardcoded_secret", "critical", "Hardcoded secret key", "CWE-798", "LL-SEC-002"),
    (r'(?i)(db_password|database_url|connection_string)\s*[:=]\s*["\'][^"\']+["\']', "hardcoded_secret", "high", "Hardcoded database credential", "CWE-798", "LL-SEC-003"),
]

API_KEY_PATTERNS = [
    (r'(?i)(api[_\-]?key|apikey|access[_\-]?key)\s*[:=]\s*["\'][A-Za-z0-9_\-\.]{16,}["\']', "api_key", "critical", "Hardcoded API key", "CWE-798", "LL-SEC-010"),
    (r'AKIA[0-9A-Z]{16}', "api_key", "critical", "AWS Access Key ID found", "CWE-798", "LL-SEC-011"),
    (r'(?i)sk-[A-Za-z0-9]{20,}', "api_key", "critical", "OpenAI API key found", "CWE-798", "LL-SEC-012"),
    (r'(?i)ghp_[A-Za-z0-9]{36,}', "api_key", "critical", "GitHub Personal Access Token found", "CWE-798", "LL-SEC-013"),
    (r'(?i)xox[baprs]-[A-Za-z0-9\-]+', "api_key", "high", "Slack token found", "CWE-798", "LL-SEC-014"),
]

VULN_PATTERNS = [
    (r'(?i)(verify\s*=\s*False|ssl_verify\s*=\s*False|check_hostname\s*=\s*False|NODE_TLS_REJECT_UNAUTHORIZED\s*=\s*["\']0["\'])', "weak_auth", "high", "SSL/TLS certificate verification disabled", "CWE-295", "LL-SEC-020"),
    (r'(?i)(MD5\s*\(|md5\s*\(|hashlib\.md5|MessageDigest\.getInstance\s*\(\s*["\']MD5["\'])', "weak_crypto", "medium", "Weak MD5 hashing used", "CWE-327", "LL-SEC-021"),
    (r'(?i)(SHA1\s*\(|sha1\s*\(|hashlib\.sha1|MessageDigest\.getInstance\s*\(\s*["\']SHA-?1["\'])', "weak_crypto", "low", "Weak SHA-1 hashing used", "CWE-327", "LL-SEC-022"),
    (r'(?i)(allow_all_origins|cors.*\*|Access-Control-Allow-Origin.*\*|allow_origin_regex\s*=\s*["\']\.\*["\'])', "weak_auth", "medium", "Overly permissive CORS configuration", "CWE-942", "LL-SEC-023"),
    (r'(?i)(\beval\s*\(|\bexec\s*\(|new\s+Function\s*\()', "code_injection", "high", "Dynamic code execution (eval/exec/Function) — injection risk", "CWE-95", "LL-SEC-024"),
    (r'(?i)(pickle\.loads|yaml\.load\s*\([^,)]+\)|ObjectInputStream)', "unsafe_deserialization", "high", "Unsafe deserialization", "CWE-502", "LL-SEC-025"),
    (r'(?i)(execute\s*\(.*\+|cursor\.execute.*%\s*|Statement\.executeQuery\s*\(.*\+)', "sql_injection", "critical", "Potential SQL injection via string concatenation", "CWE-89", "LL-SEC-026"),
    (r'(?i)(os\.system\s*\(|subprocess\.(run|Popen|call)\s*\([^)]*shell\s*=\s*True|Runtime\.getRuntime\(\)\.exec|child_process\.exec\s*\()', "command_injection", "critical", "Potential OS command injection", "CWE-78", "LL-SEC-027"),
    (r'(?i)(dangerouslySetInnerHTML|\.innerHTML\s*=|document\.write\s*\()', "xss", "high", "Potential DOM XSS sink", "CWE-79", "LL-SEC-028"),
    (r'(?i)(random\.random|random\.randint|Math\.random)', "weak_crypto", "medium", "Insecure PRNG — use secrets/crypto.randomBytes for security", "CWE-338", "LL-SEC-029"),
    (r'(?i)(print.*password|console\.log.*password|log.*password|logger.*secret)', "sensitive_logging", "high", "Sensitive data potentially logged to output", "CWE-532", "LL-SEC-030"),
]


def scan_file_security(file_path: str, source: str) -> List[Tuple]:
    """
    Returns list of (finding_type, severity, description, line_number, redacted_snippet, cwe_id, rule_id).
    """
    findings = []
    lines = source.splitlines()
    all_patterns = SECRET_PATTERNS + API_KEY_PATTERNS + VULN_PATTERNS

    for pattern, finding_type, severity, description, cwe_id, rule_id in all_patterns:
        for i, line in enumerate(lines, 1):
            stripped = line.strip()
            if stripped.startswith(("#", "//", "/*", "*")):
                continue
            if re.search(pattern, line):
                snippet = re.sub(r'(["\'])[^"\']{4,}(["\'])', r'\1[REDACTED]\2', stripped)
                findings.append((finding_type, severity, description, i, snippet[:200], cwe_id, rule_id))

    return findings


def run_semgrep_scan(workspace_path: str) -> Dict[str, List[Tuple]]:
    """
    Run Semgrep CLI if installed in the environment.
    Returns mapping of normalized relative_path -> list of finding tuples.
    Gracefully returns {} if Semgrep is not installed or times out.
    """
    if not shutil.which("semgrep"):
        return {}

    try:
        proc = subprocess.run(
            ["semgrep", "--json", "--quiet", "--config", "auto", workspace_path],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if proc.returncode not in (0, 1) or not proc.stdout:
            return {}
        data = json.loads(proc.stdout)
        by_file: Dict[str, List[Tuple]] = {}
        sev_map = {"ERROR": "critical", "WARNING": "high", "INFO": "medium"}
        for res in data.get("results", []):
            path = res.get("path", "")
            rel = os.path.relpath(path, workspace_path).replace("\\", "/")
            extra = res.get("extra", {})
            sev = sev_map.get(extra.get("severity", "WARNING"), "medium")
            msg = extra.get("message", res.get("check_id", "Semgrep finding"))
            line_num = res.get("start", {}).get("line", 1)
            cwe = ""
            cwes = extra.get("metadata", {}).get("cwe", [])
            if isinstance(cwes, list) and cwes:
                cwe = str(cwes[0]).split(":")[0]
            snippet = extra.get("lines", "")[:200]
            by_file.setdefault(rel, []).append((
                "semgrep", sev, msg, line_num, snippet, cwe or "CWE-000", res.get("check_id", "semgrep")
            ))
        return by_file
    except Exception:
        return {}


def store_security_findings(db: Session, file: SourceFile, findings: List[Tuple]) -> None:
    """Persist security findings to the database."""
    for item in findings:
        if len(item) >= 7:
            finding_type, severity, description, line_number, snippet, cwe_id, rule_id = item[:7]
        else:
            finding_type, severity, description, line_number, snippet = item[:5]
            cwe_id, rule_id = None, None
        sf = SecurityFinding(
            file_id=file.id,
            finding_type=finding_type,
            severity=severity,
            description=description,
            line_number=line_number,
            snippet=snippet,
            cwe_id=cwe_id,
            rule_id=rule_id,
        )
        db.add(sf)


def compute_security_score(files: List[SourceFile]) -> float:
    """Security score (0–100, higher = more secure) across all files."""
    if not files:
        return 100.0

    severity_deductions = {"critical": 15, "high": 8, "medium": 4, "low": 1}
    total_deduction = 0.0
    for f in files:
        for finding in f.security_findings:
            total_deduction += severity_deductions.get(finding.severity, 1)

    return round(max(0.0, 100.0 - total_deduction), 2)


def compute_file_security_score(findings: List[Tuple]) -> float:
    """Security score for a single file."""
    severity_deductions = {"critical": 25, "high": 12, "medium": 5, "low": 2}
    deduction = sum(severity_deductions.get(f[1], 1) for f in findings)
    return round(max(0.0, 100.0 - deduction), 2)
