# LegacyLens — AI-Powered Software Intelligence & Code Modernization Platform

LegacyLens is a production-grade Software Intelligence and Code Modernization Platform that analyzes, secures, and plans the modernization of legacy codebases (**Python, Java, JavaScript, and TypeScript**).

## System Architecture

```mermaid
flowchart LR
  UI["React + TypeScript + Vite UI"] -->|REST / SSE| API["FastAPI API Gateway"]
  API -->|Auth / RBAC / Rate Limit| SEC["JWT + Refresh Tokens + Audit Log"]
  API -->|Enqueue Idempotent Jobs| JM["Job Manager (ThreadPool / Redis)"]
  JM --> TS["Tree-sitter Multi-Language AST Engine"]
  TS --> SE["Security Engine (CWE + Semgrep)"]
  TS --> CG["Dependency & Call Graph (Tarjan SCC)"]
  SE --> DB[(PostgreSQL / SQLite)]
  CG --> DB
  JM --> RAG["RAG Vector Index (128-dim Embeddings)"]
  RAG --> AI["AI Modernization Engine (Structured Outputs + Tool Calling)"]
  API --> OBS["OpenTelemetry + Prometheus /api/metrics"]
```

## Key Capabilities

### 1. Multi-Language Static Analysis (`backend/app/services/parsers/`)
- **Tree-sitter AST Parsing** for Python, Java, JavaScript, and TypeScript/TSX via a modular plugin registry (`PARSER_REGISTRY`).
- **Complexity & Architecture Metrics:** Cyclomatic complexity, Sonar-style cognitive complexity, max nesting depth, per-function & per-class metrics, cohesion score, and afferent/efferent coupling ($C_a$ / $C_e$).
- **Graph & Debt Intelligence:** Module dependency graph, Tarjan's SCC circular dependency detection, function-level call graph (with documented static resolution limits), unused imports, unreachable dead code, and hybrid token/line duplicate detection.
- **Security Scanning:** Multi-language CWE-mapped rules (SQLi CWE-89, OS Command Injection CWE-78, Hardcoded Secrets CWE-798, Unsafe Deserialization CWE-502, DOM XSS CWE-79, Weak Crypto CWE-327) plus optional **Semgrep** CLI integration.

### 2. AI Modernization Engine, RAG & Evaluations (`backend/app/services/ai_service.py`, `rag_service.py`, `llm_eval.py`)
- **Provider-Agnostic LLM Abstraction:** Supports OpenAI, Groq, Mistral, Together, and Gemini OpenAI-compatible endpoints with automatic model fallback and in-memory caching.
- **Privacy-First & Prompt-Injection Defense:** Metrics-only mode by default (no raw source code transmitted), secret redaction, and `<untrusted_repo_data>` sanitization.
- **Pydantic Structured Outputs** (`StructuredRecommendationResponse`) + **Conversational RAG Assistant** (`POST /api/projects/{id}/chat`) with semantic retrieval and live metric tool calling (`get_project_overview`, `get_high_risk_files`, `get_security_findings`, `get_file_dependencies`).
- **Token & Cost Governance** (`LLMUsageLog`) and a reproducible **LLM Evaluation Framework** (`POST /api/projects/ai/evaluate`).

### 3. Scalable Backend, Security & Observability
- **Real-Time Progress:** Server-Sent Events (`GET /api/projects/{id}/events`), persistent `AnalysisJob` tracking, idempotency keys, exponential-backoff retries, and cancellation (`POST /api/projects/{id}/cancel`).
- **Application Security:** Access + rotating Refresh Tokens (`RefreshToken`), RBAC (`require_role`), strict project ownership checks (IDOR protection), Zip-Slip & Zip-Bomb archive validation, SSRF-safe GitHub URL validation, SlowAPI rate limiting, and `AuditLog`.
- **Observability:** Structured JSON logging with `X-Correlation-ID`, OpenTelemetry FastAPI instrumentation, `/api/health`, `/api/ready`, and Prometheus `/api/metrics`.

### 4. Developer Workflow & Exports
- **GitHub Integration:** HMAC-SHA256 verified webhooks (`POST /api/github/webhook`), branch-specific & token-authenticated cloning, PR before/after comparison (`GET /api/projects/{id}/compare/{base_id}`), automated PR comment markdown, and configurable CI/CD quality gates.
- **Exports:** SARIF 2.1.0, JSON, PDF, DOCX, and Metadata ZIP (`GET /api/projects/{id}/export?format=sarif|json|pdf|docx`).

## Quick Start (Local Development)

### Backend
```bash
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```
API docs: `http://localhost:8000/api/docs`

### Frontend
```bash
cd frontend
npm install
npm run dev
```
App URL: `http://localhost:5173`

### Docker Compose (Production Stack)
```bash
docker compose up --build
```
Starts PostgreSQL (`pgvector/pgvector:pg16`), Redis (`redis:7-alpine`), FastAPI backend (`:8000`), and Nginx-served React frontend (`:5173`).

## Automated Tests & Benchmarks
```bash
cd backend
pytest -v --tb=short
python benchmark.py
```
