import { useEffect, useState } from 'react';
import { useParams, Link } from 'react-router-dom';
import { motion } from 'framer-motion';
import toast from 'react-hot-toast';
import {
  LayoutDashboard, GitBranch, Bug, Shield, Map, Sparkles,
  FileDown, FileArchive, ArrowLeft, Clock, CheckCircle2, XCircle, Loader2, Cpu,
  FileCode2, Network, MessageSquare, GitCompare, Ban
} from 'lucide-react';
import type {
  CallGraphOut, DashboardSummary, DebtSummary, DependencyGraph,
  MigrationRoadmap, Project, SecuritySummary
} from '../types';
import {
  aiApi, analysisApi, debtApi, exportApi, graphApi, projectsApi, roadmapApi, securityApi
} from '../api/client';
import { useAuth } from '../context/AuthContext';
import Dashboard from '../components/Dashboard/Dashboard';
import DependencyGraphView from '../components/DependencyGraph/DependencyGraph';
import CallGraphView from '../components/CallGraph/CallGraphView';
import FileExplorer from '../components/FileExplorer/FileExplorer';
import DebtDashboard from '../components/DebtDashboard/DebtDashboard';
import SecurityDashboard from '../components/SecurityDashboard/SecurityDashboard';
import RoadmapView from '../components/Roadmap/RoadmapView';
import ChatAssistant from '../components/ChatAssistant/ChatAssistant';
import PRCompareView from '../components/PRCompare/PRCompareView';

type Tab = 'dashboard' | 'files' | 'graph' | 'call_graph' | 'debt' | 'security' | 'roadmap' | 'chat' | 'compare';

const STATUS_CONFIG: Record<string, { icon: typeof Clock; color: string; label: string; spin?: boolean }> = {
  pending: { icon: Clock, color: 'text-slate-400', label: 'Pending' },
  ingesting: { icon: Loader2, color: 'text-blue-400', label: 'Ingesting files...', spin: true },
  analyzing: { icon: Loader2, color: 'text-primary-400', label: 'Analyzing code...', spin: true },
  scoring: { icon: Loader2, color: 'text-amber-400', label: 'Computing scores...', spin: true },
  ai_processing: { icon: Sparkles, color: 'text-violet-400', label: 'AI processing...' },
  complete: { icon: CheckCircle2, color: 'text-emerald-400', label: 'Analysis complete' },
  failed: { icon: XCircle, color: 'text-red-400', label: 'Analysis failed' },
  cancelled: { icon: Ban, color: 'text-slate-400', label: 'Cancelled' },
};

const TABS: { id: Tab; label: string; icon: typeof LayoutDashboard }[] = [
  { id: 'dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { id: 'files', label: 'Files & Code', icon: FileCode2 },
  { id: 'graph', label: 'Dependency Graph', icon: GitBranch },
  { id: 'call_graph', label: 'Call Graph', icon: Network },
  { id: 'debt', label: 'Technical Debt', icon: Bug },
  { id: 'security', label: 'Security', icon: Shield },
  { id: 'roadmap', label: 'Roadmap', icon: Map },
  { id: 'chat', label: 'AI Assistant', icon: MessageSquare },
  { id: 'compare', label: 'PR & Quality Gates', icon: GitCompare },
];

export default function AnalysisPage() {
  const { id } = useParams<{ id: string }>();
  const [project, setProject] = useState<Project | null>(null);
  const [activeTab, setActiveTab] = useState<Tab>('dashboard');
  const [dashboard, setDashboard] = useState<DashboardSummary | null>(null);
  const [graph, setGraph] = useState<DependencyGraph | null>(null);
  const [callGraph, setCallGraph] = useState<CallGraphOut | null>(null);
  const [debt, setDebt] = useState<DebtSummary | null>(null);
  const [security, setSecurity] = useState<SecuritySummary | null>(null);
  const [roadmap, setRoadmap] = useState<MigrationRoadmap | null>(null);
  const [isGeneratingAI, setIsGeneratingAI] = useState(false);

  const { user } = useAuth();
  const uid = user?.id || 'guest';
  const [provider] = useState(() => localStorage.getItem(`legacylens_llm_provider_${uid}`) || 'openai');
  const [apiKey] = useState(() => localStorage.getItem(`legacylens_api_key_${uid}_${localStorage.getItem(`legacylens_llm_provider_${uid}`) || 'openai'}`) || '');

  const fetchProject = async () => {
    if (!id) return null;
    try {
      const p = await projectsApi.get(id);
      setProject(p);
      return p;
    } catch {
      return null;
    }
  };

  const loadTabData = async (tab: Tab, p?: Project) => {
    const proj = p || project;
    if (!id || !proj || proj.status !== 'complete') return;
    try {
      switch (tab) {
        case 'dashboard':
          if (!dashboard) setDashboard(await analysisApi.getDashboard(id));
          break;
        case 'graph':
          if (!graph) setGraph(await graphApi.getGraph(id));
          break;
        case 'call_graph':
          if (!callGraph) setCallGraph(await graphApi.getCallGraph(id));
          break;
        case 'debt':
          if (!debt) setDebt(await debtApi.getDebt(id));
          break;
        case 'security':
          if (!security) setSecurity(await securityApi.getSecurity(id));
          break;
        case 'roadmap':
          if (!roadmap) setRoadmap(await roadmapApi.getRoadmap(id));
          break;
      }
    } catch {
      toast.error(`Failed to load ${tab} data`);
    }
  };

  // Real-time SSE progress stream + fallback poll
  useEffect(() => {
    if (!id) return;
    let es: EventSource | null = null;
    let pollTimer: ReturnType<typeof setInterval> | null = null;

    fetchProject().then(p => {
      if (p?.status === 'complete') {
        loadTabData('dashboard', p);
        return;
      }
      if (p && !['complete', 'failed', 'cancelled'].includes(p.status)) {
        try {
          es = new EventSource(projectsApi.eventsUrl(id));
          es.onmessage = (evt) => {
            const data = JSON.parse(evt.data);
            setProject(prev => prev ? {
              ...prev,
              status: data.status,
              progress_pct: data.progress_pct,
              progress_stage: data.progress_stage,
              total_files: data.total_files,
              error_message: data.error_message,
            } : prev);

            if (['complete', 'failed', 'cancelled'].includes(data.status)) {
              es?.close();
              fetchProject().then(doneProj => {
                if (doneProj?.status === 'complete') loadTabData('dashboard', doneProj);
              });
            }
          };
          es.onerror = () => {
            es?.close();
          };
        } catch {
          // Fallback to polling if EventSource is unavailable
        }

        pollTimer = setInterval(async () => {
          const updated = await fetchProject();
          if (updated && ['complete', 'failed', 'cancelled'].includes(updated.status)) {
            if (pollTimer) clearInterval(pollTimer);
            if (updated.status === 'complete') loadTabData('dashboard', updated);
          }
        }, 3000);
      }
    });

    return () => {
      es?.close();
      if (pollTimer) clearInterval(pollTimer);
    };
  }, [id]);

  useEffect(() => {
    loadTabData(activeTab);
  }, [activeTab, project?.status]);

  const handleGenerateAI = async () => {
    if (!id) return;
    setIsGeneratingAI(true);
    try {
      const result = await aiApi.generateRecommendations(id, apiKey, provider);
      toast.success(`Generated recommendations for ${result.updated} files`);
      const narrative = await aiApi.generateNarrative(id, apiKey, provider);
      if (roadmap) setRoadmap({ ...roadmap, narrative: narrative.narrative });
      setDashboard(null);
      setTimeout(() => loadTabData('dashboard'), 100);
    } catch {
      toast.error('Failed to generate AI recommendations');
    } finally {
      setIsGeneratingAI(false);
    }
  };

  const handleCancel = async () => {
    if (!id) return;
    try {
      await projectsApi.cancel(id);
      toast.success('Cancellation requested');
      fetchProject();
    } catch {
      toast.error('Failed to cancel');
    }
  };

  if (!project) {
    return (
      <div className="flex items-center justify-center min-h-[60vh]">
        <Loader2 className="w-8 h-8 text-primary-400 animate-spin" />
      </div>
    );
  }

  const statusCfg = STATUS_CONFIG[project.status] || STATUS_CONFIG.pending;
  const isProcessing = !['complete', 'failed', 'cancelled'].includes(project.status);

  return (
    <div className="max-w-7xl mx-auto px-4 py-6">
      {/* Header */}
      <motion.div
        initial={{ opacity: 0, y: -10 }}
        animate={{ opacity: 1, y: 0 }}
        className="flex items-start justify-between gap-4 mb-6 flex-wrap"
      >
        <div>
          <Link to="/projects" className="flex items-center gap-1.5 text-sm text-slate-500 hover:text-slate-300 mb-2 transition-colors">
            <ArrowLeft className="w-4 h-4" />
            All Projects
          </Link>
          <div className="flex items-center gap-3 flex-wrap">
            <h1 className="text-2xl font-bold text-slate-100">{project.name}</h1>
            {project.status === 'complete' && project.quality_gate_passed !== null && project.quality_gate_passed !== undefined && (
              <span
                className={`text-xs font-semibold px-2.5 py-0.5 rounded-full border ${
                  project.quality_gate_passed
                    ? 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30'
                    : 'bg-red-500/15 text-red-400 border-red-500/30'
                }`}
              >
                {project.quality_gate_passed ? 'Gate: PASSED' : 'Gate: FAILED'}
              </span>
            )}
          </div>
          <div className="flex items-center gap-3 mt-2 flex-wrap">
            <div className={`flex items-center gap-1.5 text-sm ${statusCfg.color}`}>
              <statusCfg.icon className={`w-4 h-4 ${statusCfg.spin ? 'animate-spin' : ''}`} />
              {statusCfg.label}
            </div>
            <span className="text-slate-600">·</span>
            <span className="text-sm text-slate-500">{project.total_files} files</span>
            <span className="text-slate-600">·</span>
            <span className="text-sm text-slate-500 capitalize">{project.source_type}</span>
            {project.branch && (
              <>
                <span className="text-slate-600">·</span>
                <span className="text-xs font-mono text-slate-400">{project.branch}</span>
              </>
            )}
          </div>
        </div>

        {project.status === 'complete' && (
          <div className="flex items-center gap-2 flex-wrap">
            <button onClick={handleGenerateAI} disabled={isGeneratingAI} className="btn-secondary">
              {isGeneratingAI ? <Loader2 className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />}
              AI Recommendations
            </button>

            <div className="relative group z-50">
              <button className="btn-secondary">
                <FileDown className="w-4 h-4" />
                Export
              </button>
              <div className="absolute right-0 mt-2 w-52 rounded-xl overflow-hidden glass-card shadow-xl opacity-0 invisible group-hover:opacity-100 group-hover:visible transition-all duration-200 border border-slate-700/50">
                <a href={exportApi.exportReport(id!, 'pdf', apiKey, provider)} target="_blank" rel="noopener noreferrer"
                  className="flex items-center gap-3 px-4 py-2.5 text-sm text-slate-300 hover:bg-slate-800/80 hover:text-white border-b border-slate-800">
                  <FileDown className="w-4 h-4 text-red-400" /> PDF Report
                </a>
                <a href={exportApi.exportReport(id!, 'docx', apiKey, provider)} target="_blank" rel="noopener noreferrer"
                  className="flex items-center gap-3 px-4 py-2.5 text-sm text-slate-300 hover:bg-slate-800/80 hover:text-white border-b border-slate-800">
                  <FileDown className="w-4 h-4 text-blue-400" /> DOCX Report
                </a>
                <a href={exportApi.exportReport(id!, 'sarif')} target="_blank" rel="noopener noreferrer"
                  className="flex items-center gap-3 px-4 py-2.5 text-sm text-slate-300 hover:bg-slate-800/80 hover:text-white border-b border-slate-800">
                  <Shield className="w-4 h-4 text-amber-400" /> SARIF 2.1.0
                </a>
                <a href={exportApi.exportReport(id!, 'json')} target="_blank" rel="noopener noreferrer"
                  className="flex items-center gap-3 px-4 py-2.5 text-sm text-slate-300 hover:bg-slate-800/80 hover:text-white border-b border-slate-800">
                  <FileCode2 className="w-4 h-4 text-cyan-400" /> JSON Report
                </a>
                <a href={exportApi.exportMetadata(id!)} target="_blank" rel="noopener noreferrer"
                  className="flex items-center gap-3 px-4 py-2.5 text-sm text-slate-300 hover:bg-slate-800/80 hover:text-white">
                  <FileArchive className="w-4 h-4 text-green-400" /> Metadata ZIP
                </a>
              </div>
            </div>
          </div>
        )}
      </motion.div>

      {/* Real-time SSE progress bar */}
      {isProcessing && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          className="glass-card p-8 text-center mb-6 space-y-4"
        >
          <Cpu className="w-12 h-12 text-primary-400 mx-auto animate-pulse" />
          <div>
            <h2 className="text-lg font-semibold text-slate-200">{project.progress_stage || statusCfg.label}</h2>
            <p className="text-sm text-slate-400 mt-1">
              Running Tree-sitter AST parsing, security scanning, coupling analysis & RAG indexing...
            </p>
          </div>
          <div className="max-w-md mx-auto">
            <div className="flex justify-between text-xs text-slate-400 mb-1.5">
              <span>{project.status}</span>
              <span>{project.progress_pct ?? 0}%</span>
            </div>
            <div className="w-full h-2.5 bg-slate-800 rounded-full overflow-hidden">
              <div
                className="h-full bg-gradient-to-r from-primary-500 to-violet-500 transition-all duration-300"
                style={{ width: `${Math.max(5, project.progress_pct ?? 5)}%` }}
              />
            </div>
          </div>
          <button onClick={handleCancel} className="btn-secondary text-xs px-4 py-1.5 mx-auto inline-flex items-center gap-1.5">
            <Ban className="w-3.5 h-3.5" /> Cancel Analysis
          </button>
        </motion.div>
      )}

      {project.status === 'failed' && (
        <div className="glass-card p-6 border-red-500/40 bg-red-500/5 mb-6">
          <div className="flex items-center gap-3 text-red-400">
            <XCircle className="w-5 h-5 shrink-0" />
            <div>
              <p className="font-semibold">Analysis failed</p>
              <p className="text-sm text-slate-400 mt-0.5">{project.error_message || 'Unknown error'}</p>
            </div>
          </div>
        </div>
      )}

      {project.status === 'complete' && (
        <>
          <div className="flex items-center gap-1 border-b border-slate-700/60 mb-6 flex-wrap pb-px">
            {TABS.map(({ id: tabId, label, icon: Icon }) => {
              const active = activeTab === tabId;
              return (
                <button
                  key={tabId}
                  onClick={() => setActiveTab(tabId)}
                  className={`flex items-center gap-1.5 px-3 py-2 text-xs sm:text-sm font-medium border-b-2 transition-all whitespace-nowrap ${
                    active
                      ? 'border-primary-500 text-primary-400'
                      : 'border-transparent text-slate-500 hover:text-slate-300'
                  }`}
                >
                  <Icon className="w-4 h-4" />
                  {label}
                </button>
              );
            })}
          </div>

          {activeTab === 'dashboard' && (dashboard ? <Dashboard data={dashboard} /> : <TabLoader />)}
          {activeTab === 'files' && <FileExplorer projectId={id!} />}
          {activeTab === 'graph' && (graph ? <DependencyGraphView graph={graph} /> : <TabLoader />)}
          {activeTab === 'call_graph' && (callGraph ? <CallGraphView data={callGraph} /> : <TabLoader />)}
          {activeTab === 'debt' && (debt ? <DebtDashboard data={debt} /> : <TabLoader />)}
          {activeTab === 'security' && (security ? <SecurityDashboard data={security} /> : <TabLoader />)}
          {activeTab === 'roadmap' && (roadmap ? <RoadmapView data={roadmap} projectId={id!} /> : <TabLoader />)}
          {activeTab === 'chat' && <ChatAssistant projectId={id!} apiKey={apiKey} provider={provider} />}
          {activeTab === 'compare' && <PRCompareView project={project} />}
        </>
      )}
    </div>
  );
}

function TabLoader() {
  return (
    <div className="flex items-center justify-center py-20">
      <Loader2 className="w-7 h-7 text-primary-400 animate-spin" />
    </div>
  );
}
