import { useEffect, useState } from 'react';
import { GitCompare, CheckCircle2, XCircle, Copy } from 'lucide-react';
import toast from 'react-hot-toast';
import type { PRComparisonOut, Project } from '../../types';
import { projectsApi } from '../../api/client';

interface Props {
  project: Project;
}

export default function PRCompareView({ project }: Props) {
  const [projects, setProjects] = useState<Project[]>([]);
  const [baseId, setBaseId] = useState('');
  const [comparison, setComparison] = useState<PRComparisonOut | null>(null);
  const [prMarkdown, setPrMarkdown] = useState('');

  useEffect(() => {
    projectsApi.list().then(res => {
      const others = res.projects.filter(p => p.id !== project.id && p.status === 'complete');
      setProjects(others);
      if (others.length > 0) setBaseId(others[0].id);
    });
    projectsApi.getPrComment(project.id).then(res => setPrMarkdown(res.markdown)).catch(() => {});
  }, [project.id]);

  const runCompare = async () => {
    if (!baseId) return;
    try {
      const res = await projectsApi.compare(project.id, baseId);
      setComparison(res);
    } catch {
      toast.error('Comparison failed');
    }
  };

  return (
    <div className="space-y-6">
      {/* Quality Gate Card */}
      <div className="glass-card p-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-bold text-slate-100">CI/CD Quality Gates</h2>
          {project.quality_gate_passed !== null && project.quality_gate_passed !== undefined && (
            <span
              className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-semibold ${
                project.quality_gate_passed
                  ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30'
                  : 'bg-red-500/15 text-red-400 border border-red-500/30'
              }`}
            >
              {project.quality_gate_passed ? <CheckCircle2 className="w-4 h-4" /> : <XCircle className="w-4 h-4" />}
              {project.quality_gate_passed ? 'Quality Gate Passed' : 'Quality Gate Failed'}
            </span>
          )}
        </div>
        {project.quality_gate_report?.checks ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            {project.quality_gate_report.checks.map(c => (
              <div key={c.gate} className="p-3 rounded-xl bg-slate-900/60 border border-slate-700/60">
                <div className="text-xs text-slate-400">{c.gate}</div>
                <div className="text-lg font-bold text-slate-100 mt-0.5">{c.actual}</div>
                <div className={`text-xs mt-1 ${c.passed ? 'text-emerald-400' : 'text-red-400'}`}>
                  Threshold: {c.threshold} ({c.passed ? 'PASS' : 'FAIL'})
                </div>
              </div>
            ))}
          </div>
        ) : (
          <p className="text-sm text-slate-400">Quality gate evaluation will appear once analysis completes.</p>
        )}
      </div>

      {/* Before/After Comparison */}
      <div className="glass-card p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <GitCompare className="w-5 h-5 text-primary-400" />
            <h2 className="text-lg font-bold text-slate-100">Before / After Project Comparison</h2>
          </div>
          <div className="flex items-center gap-2">
            <select
              value={baseId}
              onChange={e => setBaseId(e.target.value)}
              className="bg-slate-900/80 border border-slate-700 rounded-xl px-3 py-2 text-sm text-slate-200"
            >
              {projects.length === 0 && <option value="">No other completed projects</option>}
              {projects.map(p => (
                <option key={p.id} value={p.id}>
                  Base: {p.name}
                </option>
              ))}
            </select>
            <button onClick={runCompare} disabled={!baseId} className="btn-primary text-sm px-4 py-2 disabled:opacity-50">
              Compare
            </button>
          </div>
        </div>

        {comparison && (
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 pt-2">
            <div className="p-3 rounded-xl bg-slate-900/60 border border-slate-700/60">
              <div className="text-xs text-slate-400">Risk Delta</div>
              <div className={`text-lg font-bold ${comparison.risk_delta <= 0 ? 'text-emerald-400' : 'text-red-400'}`}>
                {comparison.risk_delta > 0 ? '+' : ''}{comparison.risk_delta}
              </div>
            </div>
            <div className="p-3 rounded-xl bg-slate-900/60 border border-slate-700/60">
              <div className="text-xs text-slate-400">Security Delta</div>
              <div className={`text-lg font-bold ${comparison.security_delta >= 0 ? 'text-emerald-400' : 'text-red-400'}`}>
                {comparison.security_delta > 0 ? '+' : ''}{comparison.security_delta}
              </div>
            </div>
            <div className="p-3 rounded-xl bg-slate-900/60 border border-slate-700/60">
              <div className="text-xs text-slate-400">Debt Delta</div>
              <div className={`text-lg font-bold ${comparison.debt_delta <= 0 ? 'text-emerald-400' : 'text-red-400'}`}>
                {comparison.debt_delta > 0 ? '+' : ''}{comparison.debt_delta}
              </div>
            </div>
            <div className="p-3 rounded-xl bg-slate-900/60 border border-slate-700/60">
              <div className="text-xs text-slate-400">Readiness Delta</div>
              <div className={`text-lg font-bold ${comparison.readiness_delta >= 0 ? 'text-emerald-400' : 'text-red-400'}`}>
                {comparison.readiness_delta > 0 ? '+' : ''}{comparison.readiness_delta}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Automated PR Comment Preview */}
      {prMarkdown && (
        <div className="glass-card p-6 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-bold text-slate-100">Automated GitHub PR Comment</h3>
            <button
              onClick={() => {
                navigator.clipboard.writeText(prMarkdown);
                toast.success('Copied PR markdown');
              }}
              className="btn-secondary text-xs px-3 py-1.5 flex items-center gap-1.5"
            >
              <Copy className="w-3.5 h-3.5" /> Copy Markdown
            </button>
          </div>
          <pre className="bg-slate-950/90 border border-slate-800 rounded-xl p-4 text-xs font-mono text-slate-300 overflow-x-auto whitespace-pre-wrap">
            {prMarkdown}
          </pre>
        </div>
      )}
    </div>
  );
}
