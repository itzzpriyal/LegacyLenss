import enum
import uuid
from datetime import datetime
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Enum as SAEnum,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import relationship
from app.database import Base


class ProjectStatus(str, enum.Enum):
    PENDING = "pending"
    INGESTING = "ingesting"
    ANALYZING = "analyzing"
    SCORING = "scoring"
    AI_PROCESSING = "ai_processing"
    COMPLETE = "complete"
    FAILED = "failed"
    CANCELLED = "cancelled"


class SourceType(str, enum.Enum):
    ZIP = "zip"
    GITHUB = "github"


class RiskLevel(str, enum.Enum):
    LOW = "Low"
    MEDIUM = "Medium"
    HIGH = "High"
    CRITICAL = "Critical"


class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    email = Column(String, unique=True, nullable=False, index=True)
    hashed_password = Column(String, nullable=False)
    role = Column(String, default="member", nullable=False)  # admin | member | viewer
    created_at = Column(DateTime, default=datetime.utcnow)

    projects = relationship("Project", back_populates="owner", cascade="all, delete-orphan")
    refresh_tokens = relationship("RefreshToken", back_populates="user", cascade="all, delete-orphan")


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String, unique=True, nullable=False, index=True)
    expires_at = Column(DateTime, nullable=False)
    revoked = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="refresh_tokens")


class Project(Base):
    __tablename__ = "projects"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    name = Column(String, nullable=False)
    source_type = Column(SAEnum(SourceType), nullable=False)
    source_url = Column(String, nullable=True)
    branch = Column(String, nullable=True)
    commit_sha = Column(String, nullable=True)
    base_project_id = Column(String, nullable=True)
    status = Column(SAEnum(ProjectStatus), default=ProjectStatus.PENDING, index=True)
    progress_pct = Column(Integer, default=0)
    progress_stage = Column(String, default="pending")
    cancelled = Column(Boolean, default=False)
    workspace_path = Column(String, nullable=True)
    total_files = Column(Integer, default=0)
    avg_risk_score = Column(Float, default=0.0)
    overall_debt_score = Column(Float, default=0.0)
    overall_security_score = Column(Float, default=0.0)
    migration_readiness_score = Column(Float, default=0.0)
    quality_gate_passed = Column(Boolean, nullable=True)
    quality_gate_report = Column(JSON, nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    owner = relationship("User", back_populates="projects")
    files = relationship("SourceFile", back_populates="project", cascade="all, delete-orphan")
    dependencies = relationship("Dependency", back_populates="project", cascade="all, delete-orphan")
    jobs = relationship("AnalysisJob", back_populates="project", cascade="all, delete-orphan")
    embeddings = relationship("ProjectEmbedding", back_populates="project", cascade="all, delete-orphan")


class SourceFile(Base):
    __tablename__ = "source_files"
    __table_args__ = (
        Index("ix_source_files_project_risk", "project_id", "risk_score"),
        Index("ix_source_files_project_lang", "project_id", "language"),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    relative_path = Column(String, nullable=False)
    language = Column(String, nullable=False)
    file_hash = Column(String, nullable=True)
    loc = Column(Integer, default=0)
    file_size_bytes = Column(Integer, default=0)
    num_classes = Column(Integer, default=0)
    num_functions = Column(Integer, default=0)
    cyclomatic_complexity = Column(Float, default=0.0)
    cognitive_complexity = Column(Float, default=0.0)
    max_nesting_depth = Column(Integer, default=0)
    import_count = Column(Integer, default=0)
    internal_dep_count = Column(Integer, default=0)
    external_dep_count = Column(Integer, default=0)
    cohesion_score = Column(Float, default=1.0)
    coupling_afferent = Column(Integer, default=0)
    coupling_efferent = Column(Integer, default=0)
    unused_imports_count = Column(Integer, default=0)
    dead_code_count = Column(Integer, default=0)
    has_duplicate_code = Column(Boolean, default=False)
    has_circular_dep = Column(Boolean, default=False)
    has_hardcoded_secrets = Column(Boolean, default=False)
    has_hardcoded_api_keys = Column(Boolean, default=False)
    has_god_class = Column(Boolean, default=False)
    has_long_methods = Column(Boolean, default=False)
    feature_vector = Column(JSON, nullable=True)
    risk_score = Column(Float, default=0.0)
    risk_level = Column(SAEnum(RiskLevel), default=RiskLevel.LOW)
    risk_factors = Column(JSON, nullable=True)
    security_score = Column(Float, default=100.0)
    debt_score = Column(Float, default=0.0)
    ai_recommendation = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    project = relationship("Project", back_populates="files")
    source_dependencies = relationship(
        "Dependency", foreign_keys="Dependency.source_file_id",
        back_populates="source_file", cascade="all, delete-orphan",
    )
    target_dependencies = relationship(
        "Dependency", foreign_keys="Dependency.target_file_id",
        back_populates="target_file",
    )
    security_findings = relationship("SecurityFinding", back_populates="file", cascade="all, delete-orphan")
    debt_items = relationship("DebtItem", back_populates="file", cascade="all, delete-orphan")


class Dependency(Base):
    __tablename__ = "dependencies"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    source_file_id = Column(String, ForeignKey("source_files.id", ondelete="CASCADE"), nullable=False)
    target_file_id = Column(String, ForeignKey("source_files.id", ondelete="CASCADE"), nullable=False)
    dep_type = Column(String, default="import")  # import | call | reference

    project = relationship("Project", back_populates="dependencies")
    source_file = relationship("SourceFile", foreign_keys=[source_file_id], back_populates="source_dependencies")
    target_file = relationship("SourceFile", foreign_keys=[target_file_id], back_populates="target_dependencies")


class SecurityFinding(Base):
    __tablename__ = "security_findings"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    file_id = Column(String, ForeignKey("source_files.id", ondelete="CASCADE"), nullable=False, index=True)
    finding_type = Column(String, nullable=False)
    severity = Column(String, nullable=False)
    description = Column(Text, nullable=False)
    line_number = Column(Integer, nullable=True)
    snippet = Column(Text, nullable=True)
    cwe_id = Column(String, nullable=True)
    rule_id = Column(String, nullable=True)

    file = relationship("SourceFile", back_populates="security_findings")


class DebtItem(Base):
    __tablename__ = "debt_items"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    file_id = Column(String, ForeignKey("source_files.id", ondelete="CASCADE"), nullable=False, index=True)
    category = Column(String, nullable=False)
    description = Column(Text, nullable=False)
    severity = Column(String, default="medium")

    file = relationship("SourceFile", back_populates="debt_items")


class AnalysisJob(Base):
    __tablename__ = "analysis_jobs"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    idempotency_key = Column(String, unique=True, nullable=True, index=True)
    status = Column(String, default="pending", index=True)  # pending | running | complete | failed | cancelled
    stage = Column(String, default="queued")
    progress_pct = Column(Integer, default=0)
    retries = Column(Integer, default=0)
    max_retries = Column(Integer, default=3)
    priority = Column(Integer, default=5)
    error_message = Column(Text, nullable=True)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    project = relationship("Project", back_populates="jobs")


class LLMUsageLog(Base):
    __tablename__ = "llm_usage_logs"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(String, nullable=True, index=True)
    user_id = Column(String, nullable=True, index=True)
    provider = Column(String, nullable=False)
    model = Column(String, nullable=False)
    operation = Column(String, nullable=False)
    prompt_tokens = Column(Integer, default=0)
    completion_tokens = Column(Integer, default=0)
    total_tokens = Column(Integer, default=0)
    estimated_cost_usd = Column(Float, default=0.0)
    latency_ms = Column(Float, default=0.0)
    cached = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, nullable=True, index=True)
    action = Column(String, nullable=False, index=True)
    resource_type = Column(String, nullable=False)
    resource_id = Column(String, nullable=True)
    ip_address = Column(String, nullable=True)
    details = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)


class ProjectEmbedding(Base):
    __tablename__ = "project_embeddings"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    file_id = Column(String, nullable=True)
    chunk_type = Column(String, nullable=False)  # file_summary | security | debt | doc
    content = Column(Text, nullable=False)
    embedding = Column(JSON, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    project = relationship("Project", back_populates="embeddings")
