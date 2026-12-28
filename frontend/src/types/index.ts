// ──────────── Project Types ────────────────────────────────────────────────

export type ProjectStatus =
  | "pending" | "ingesting" | "analyzing" | "scoring"
  | "ai_processing" | "complete" | "failed" | "cancelled";

export type SourceType = "zip" | "github";
export type RiskLevel = "Low" | "Medium" | "High" | "Critical";
export type Language = "python" | "java" | "javascript" | "typescript";

export interface QualityGateCheck {
  gate: string;
  threshold: string;
  actual: number;
  passed: boolean;
}

export interface QualityGateReport {
  passed: boolean;
  checks: QualityGateCheck[];
}

export interface Project {
  id: string;
  name: string;
  source_type: SourceType;
  source_url: string | null;
  branch?: string | null;
  commit_sha?: string | null;
  base_project_id?: string | null;
  status: ProjectStatus;
  progress_pct: number;
  progress_stage: string;
  total_files: number;
  avg_risk_score: number;
  overall_debt_score: number;
  overall_security_score: number;
  migration_readiness_score: number;
  quality_gate_passed?: boolean | null;
  quality_gate_report?: QualityGateReport | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProjectList {
  projects: Project[];
  total: number;
}

// ──────────── File Types ───────────────────────────────────────────────────

export interface FunctionMetric {
  name: string;
  start_line: number;
  end_line: number;
  loc: number;
  cyclomatic_complexity: number;
  cognitive_complexity: number;
  nesting_depth: number;
  param_count: number;
}

export interface SourceFile {
  id: string;
  project_id: string;
  relative_path: string;
  language: Language;
  loc: number;
  file_size_bytes: number;
  num_classes: number;
  num_functions: number;
  cyclomatic_complexity: number;
  cognitive_complexity: number;
  max_nesting_depth: number;
  import_count: number;
  internal_dep_count: number;
  external_dep_count: number;
  cohesion_score: number;
  coupling_afferent: number;
  coupling_efferent: number;
  unused_imports_count: number;
  dead_code_count: number;
  has_duplicate_code: boolean;
  has_circular_dep: boolean;
  has_hardcoded_secrets: boolean;
  has_hardcoded_api_keys: boolean;
  has_god_class: boolean;
  has_long_methods: boolean;
  feature_vector: Record<string, unknown> | null;
  risk_score: number;
  risk_level: RiskLevel;
  risk_factors: string[] | null;
  security_score: number;
  debt_score: number;
  ai_recommendation: string | null;
}

export interface FileList {
  files: SourceFile[];
  total: number;
}

export interface FileSourcePreview {
  file_id: string;
  relative_path: string;
  language: string;
  content: string;
  total_lines: number;
  truncated: boolean;
}

// ──────────── Dashboard Types ──────────────────────────────────────────────

export interface RiskDistribution {
  low: number;
  medium: number;
  high: number;
  critical: number;
}

export interface DashboardSummary {
  project: Project;
  risk_distribution: RiskDistribution;
  top_risky_files: SourceFile[];
  top_debt_files: SourceFile[];
}

// ──────────── Graph & Call Graph Types ─────────────────────────────────────

export interface GraphNode {
  id: string;
  label: string;
  risk_score: number;
  risk_level: RiskLevel;
  language: Language;
  loc: number;
  num_functions: number;
  num_classes: number;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  dep_type: string;
}

export interface DependencyGraph {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export interface CallGraphNode {
  id: string;
  function_name: string;
  file_path: string;
  file_id: string;
  cyclomatic_complexity: number;
  cognitive_complexity: number;
  loc: number;
}

export interface CallGraphEdge {
  id: string;
  source: string;
  target: string;
  line: number;
  resolution: "intra_file" | "cross_file" | "unresolved";
}

export interface CallGraphOut {
  nodes: CallGraphNode[];
  edges: CallGraphEdge[];
  limitations: string[];
}

// ──────────── Debt Types ───────────────────────────────────────────────────

export type DebtCategory =
  | "god_class" | "long_method" | "circular_dep"
  | "duplicate_code" | "hardcoded_value";

export interface DebtItem {
  id: string;
  file_id: string;
  file_path: string;
  category: DebtCategory;
  description: string;
  severity: string;
}

export interface DebtSummary {
  overall_debt_score: number;
  items: DebtItem[];
  by_category: Record<string, number>;
}

// ──────────── Security Types ───────────────────────────────────────────────

export type FindingType = string;
export type Severity = "critical" | "high" | "medium" | "low";

export interface SecurityFinding {
  id: string;
  file_id: string;
  file_path: string;
  finding_type: FindingType;
  severity: Severity;
  description: string;
  line_number: number | null;
  snippet: string | null;
  cwe_id?: string | null;
  rule_id?: string | null;
}

export interface SecuritySummary {
  overall_security_score: number;
  total_findings: number;
  findings: SecurityFinding[];
  by_type: Record<string, number>;
  by_severity: Record<string, number>;
}

// ──────────── Roadmap Types ────────────────────────────────────────────────

export interface RoadmapPhase {
  phase_number: number;
  name: string;
  description: string;
  files: string[];
  estimated_complexity: "Low" | "Medium" | "High";
}

export interface MigrationRoadmap {
  project_id: string;
  phases: RoadmapPhase[];
  narrative: string | null;
}

// ──────────── AI & Chat Types ──────────────────────────────────────────────

export interface AIRecommendation {
  file_id: string;
  path: string;
  recommendation: string;
}

export interface AIRecommendationsResponse {
  updated: number;
  recommendations: AIRecommendation[];
}

export interface ChatCitation {
  chunk_id: string;
  file_id: string | null;
  chunk_type: string;
  score: number;
  content: string;
}

export interface ChatResponse {
  answer: string;
  citations: ChatCitation[];
  tools_used: string[];
  tokens_used: number;
  estimated_cost_usd: number;
  provider_used: string;
}

export interface PRComparisonOut {
  head_project_id: string;
  base_project_id: string;
  risk_delta: number;
  debt_delta: number;
  security_delta: number;
  readiness_delta: number;
  added_files: string[];
  removed_files: string[];
  worsened_files: Array<{ path: string; base_risk: number; head_risk: number; delta: number }>;
  improved_files: Array<{ path: string; base_risk: number; head_risk: number; delta: number }>;
}
