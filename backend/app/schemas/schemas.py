from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from app.models.models import ProjectStatus, SourceType, RiskLevel


# ──────────── Auth Schemas ────────────

class UserCreate(BaseModel):
    email: str
    password: str


class UserLogin(BaseModel):
    email: str
    password: str


class UserOut(BaseModel):
    id: str
    email: str
    role: str = "member"
    created_at: datetime
    model_config = {"from_attributes": True}


class Token(BaseModel):
    access_token: str
    refresh_token: Optional[str] = None
    token_type: str = "bearer"
    user: UserOut


class RefreshTokenRequest(BaseModel):
    refresh_token: str


# ──────────── Project Schemas ────────────

class ProjectCreate(BaseModel):
    name: str
    source_type: SourceType
    source_url: Optional[str] = None


class ProjectOut(BaseModel):
    id: str
    name: str
    source_type: SourceType
    source_url: Optional[str]
    branch: Optional[str] = None
    commit_sha: Optional[str] = None
    base_project_id: Optional[str] = None
    status: ProjectStatus
    progress_pct: int = 0
    progress_stage: str = "pending"
    total_files: int
    avg_risk_score: float
    overall_debt_score: float
    overall_security_score: float
    migration_readiness_score: float
    quality_gate_passed: Optional[bool] = None
    quality_gate_report: Optional[Dict[str, Any]] = None
    error_message: Optional[str]
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ProjectList(BaseModel):
    projects: List[ProjectOut]
    total: int


# ──────────── File Schemas ────────────

class SourceFileOut(BaseModel):
    id: str
    project_id: str
    relative_path: str
    language: str
    loc: int
    file_size_bytes: int
    num_classes: int
    num_functions: int
    cyclomatic_complexity: float
    cognitive_complexity: float = 0.0
    max_nesting_depth: int
    import_count: int
    internal_dep_count: int
    external_dep_count: int
    cohesion_score: float = 1.0
    coupling_afferent: int = 0
    coupling_efferent: int = 0
    unused_imports_count: int = 0
    dead_code_count: int = 0
    has_duplicate_code: bool
    has_circular_dep: bool
    has_hardcoded_secrets: bool
    has_hardcoded_api_keys: bool
    has_god_class: bool
    has_long_methods: bool
    feature_vector: Optional[Dict[str, Any]]
    risk_score: float
    risk_level: RiskLevel
    risk_factors: Optional[List[str]]
    security_score: float
    debt_score: float
    ai_recommendation: Optional[str]

    model_config = {"from_attributes": True}


class FileList(BaseModel):
    files: List[SourceFileOut]
    total: int


class FileSourcePreview(BaseModel):
    file_id: str
    relative_path: str
    language: str
    content: str
    total_lines: int
    truncated: bool = False


# ──────────── Graph Schemas ────────────

class GraphNode(BaseModel):
    id: str
    label: str
    risk_score: float
    risk_level: str
    language: str
    loc: int
    num_functions: int
    num_classes: int


class GraphEdge(BaseModel):
    id: str
    source: str
    target: str
    dep_type: str


class DependencyGraph(BaseModel):
    nodes: List[GraphNode]
    edges: List[GraphEdge]


class CallGraphNode(BaseModel):
    id: str
    function_name: str
    file_path: str
    file_id: str
    cyclomatic_complexity: float
    cognitive_complexity: float
    loc: int


class CallGraphEdge(BaseModel):
    id: str
    source: str
    target: str
    line: int
    resolution: str  # "intra_file" | "cross_file" | "unresolved"


class CallGraphOut(BaseModel):
    nodes: List[CallGraphNode]
    edges: List[CallGraphEdge]
    limitations: List[str]


# ──────────── Debt Schemas ────────────

class DebtItemOut(BaseModel):
    id: str
    file_id: str
    file_path: str
    category: str
    description: str
    severity: str

    model_config = {"from_attributes": True}


class DebtSummary(BaseModel):
    overall_debt_score: float
    items: List[DebtItemOut]
    by_category: Dict[str, int]


# ──────────── Security Schemas ────────────

class SecurityFindingOut(BaseModel):
    id: str
    file_id: str
    file_path: str
    finding_type: str
    severity: str
    description: str
    line_number: Optional[int]
    snippet: Optional[str]
    cwe_id: Optional[str] = None
    rule_id: Optional[str] = None

    model_config = {"from_attributes": True}


class SecuritySummary(BaseModel):
    overall_security_score: float
    total_findings: int
    findings: List[SecurityFindingOut]
    by_type: Dict[str, int]
    by_severity: Dict[str, int]


# ──────────── Roadmap Schemas ────────────

class RoadmapPhase(BaseModel):
    phase_number: int
    name: str
    description: str
    files: List[str]
    estimated_complexity: str


class MigrationRoadmap(BaseModel):
    project_id: str
    phases: List[RoadmapPhase]
    narrative: Optional[str] = None


# ──────────── AI & RAG Schemas ────────────

class StructuredRecommendationItem(BaseModel):
    title: str
    severity: str = Field(description="critical | high | medium | low")
    priority: int = Field(ge=1, le=5)
    estimated_effort: str = Field(description="low | medium | high")
    expected_impact: str
    category: str = Field(description="refactoring | architecture | security | dependency_modernization")
    evidence: List[str]
    action_steps: List[str]


class StructuredRecommendationResponse(BaseModel):
    summary: str
    recommendations: List[StructuredRecommendationItem]
    legacy_dependency_upgrades: List[str] = Field(default_factory=list)


class AIRecommendationRequest(BaseModel):
    project_id: str
    api_key: Optional[str] = None
    provider: str = "openai"
    model: Optional[str] = None
    metrics_only: bool = True


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    question: str
    history: List[ChatMessage] = Field(default_factory=list)
    api_key: Optional[str] = None
    provider: str = "openai"
    model: Optional[str] = None
    metrics_only: bool = True


class ChatResponse(BaseModel):
    answer: str
    citations: List[Dict[str, Any]] = Field(default_factory=list)
    tools_used: List[str] = Field(default_factory=list)
    tokens_used: int = 0
    estimated_cost_usd: float = 0.0
    provider_used: str = "fallback"


class ReportRequest(BaseModel):
    project_id: str
    format: str = "pdf"
    api_key: Optional[str] = None
    provider: str = "openai"


# ──────────── Quality Gate & PR Comparison ────────────

class QualityGateConfig(BaseModel):
    max_avg_risk_score: float = 65.0
    min_security_score: float = 70.0
    max_critical_findings: int = 0
    max_debt_score: float = 60.0


class PRComparisonOut(BaseModel):
    head_project_id: str
    base_project_id: str
    risk_delta: float
    debt_delta: float
    security_delta: float
    readiness_delta: float
    added_files: List[str]
    removed_files: List[str]
    worsened_files: List[Dict[str, Any]]
    improved_files: List[Dict[str, Any]]


# ──────────── Dashboard Schemas ────────────

class RiskDistribution(BaseModel):
    low: int
    medium: int
    high: int
    critical: int


class DashboardSummary(BaseModel):
    project: ProjectOut
    risk_distribution: RiskDistribution
    top_risky_files: List[SourceFileOut]
    top_debt_files: List[SourceFileOut]
