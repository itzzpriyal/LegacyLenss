import { useEffect, useState } from 'react';
import { Search, FileCode2, Code2, AlertTriangle, X, Cpu } from 'lucide-react';
import type { FileSourcePreview, FunctionMetric, SourceFile } from '../../types';
import { analysisApi } from '../../api/client';
import RiskBadge from '../shared/RiskBadge';

interface Props {
  projectId: string;
}

export default function FileExplorer({ projectId }: Props) {
  const [files, setFiles] = useState<SourceFile[]>([]);
  const [total, setTotal] = useState(0);
  const [search, setSearch] = useState('');
  const [language, setLanguage] = useState('');
  const [riskLevel, setRiskLevel] = useState('');
  const [loading, setLoading] = useState(false);

  const [selectedFile, setSelectedFile] = useState<SourceFile | null>(null);
  const [sourcePreview, setSourcePreview] = useState<FileSourcePreview | null>(null);
  const [loadingSource, setLoadingSource] = useState(false);

  const loadFiles = async () => {
    setLoading(true);
    try {
      const res = await analysisApi.getFiles(projectId, {
        search: search || undefined,
        language: language || undefined,
        risk_level: riskLevel || undefined,
        limit: 100,
      });
      setFiles(res.files);
      setTotal(res.total);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadFiles();
  }, [projectId, language, riskLevel]);

  const openFile = async (f: SourceFile) => {
    setSelectedFile(f);
    setSourcePreview(null);
    setLoadingSource(true);
    try {
      const src = await analysisApi.getFileSource(projectId, f.id);
      setSourcePreview(src);
    } catch {
      setSourcePreview(null);
    } finally {
      setLoadingSource(false);
    }
  };

  const fv = (selectedFile?.feature_vector || {}) as Record<string, unknown>;
  const functionsDetail = (fv.functions_detail as FunctionMetric[] | undefined) || [];
  const unusedImports = (fv.unused_imports as string[] | undefined) || [];

  return (
    <div className="space-y-4">
      {/* Filter bar */}
      <div className="glass-card p-4 flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            value={search}
            onChange={e => setSearch(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && loadFiles()}
            placeholder="Search file path (press Enter)..."
            className="w-full bg-slate-900/80 border border-slate-700 rounded-xl pl-9 pr-3 py-2 text-sm text-slate-100 focus:outline-none focus:border-primary-500"
          />
        </div>
        <select
          value={language}
          onChange={e => setLanguage(e.target.value)}
          className="bg-slate-900/80 border border-slate-700 rounded-xl px-3 py-2 text-sm text-slate-200"
        >
          <option value="">All Languages</option>
          <option value="python">Python</option>
          <option value="java">Java</option>
          <option value="javascript">JavaScript</option>
          <option value="typescript">TypeScript</option>
        </select>
        <select
          value={riskLevel}
          onChange={e => setRiskLevel(e.target.value)}
          className="bg-slate-900/80 border border-slate-700 rounded-xl px-3 py-2 text-sm text-slate-200"
        >
          <option value="">All Risk Levels</option>
          <option value="Critical">Critical</option>
          <option value="High">High</option>
          <option value="Medium">Medium</option>
          <option value="Low">Low</option>
        </select>
        <button onClick={loadFiles} className="btn-secondary text-sm px-4 py-2">
          Filter ({total})
        </button>
      </div>

      {/* Table */}
      <div className="glass-card overflow-x-auto">
        <table className="w-full text-sm text-left">
          <thead className="text-xs text-slate-400 border-b border-slate-700/60 bg-slate-900/40">
            <tr>
              <th className="px-4 py-3">File</th>
              <th className="px-3 py-3">Lang</th>
              <th className="px-3 py-3">LOC</th>
              <th className="px-3 py-3">CC / Cog</th>
              <th className="px-3 py-3">Coupling (Ca/Ce)</th>
              <th className="px-3 py-3">Risk</th>
              <th className="px-3 py-3">Security</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/70">
            {loading ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-400">Loading files...</td>
              </tr>
            ) : files.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-400">No matching files found.</td>
              </tr>
            ) : (
              files.map(f => (
                <tr
                  key={f.id}
                  onClick={() => openFile(f)}
                  className="hover:bg-slate-800/50 cursor-pointer transition"
                >
                  <td className="px-4 py-3 font-mono text-xs text-primary-300 flex items-center gap-2">
                    <FileCode2 className="w-4 h-4 shrink-0 text-slate-400" />
                    <span className="truncate max-w-xs">{f.relative_path}</span>
                  </td>
                  <td className="px-3 py-3 text-slate-300 capitalize">{f.language}</td>
                  <td className="px-3 py-3 text-slate-300">{f.loc}</td>
                  <td className="px-3 py-3 text-slate-300">
                    {f.cyclomatic_complexity.toFixed(1)} / {f.cognitive_complexity.toFixed(1)}
                  </td>
                  <td className="px-3 py-3 text-slate-400 font-mono text-xs">
                    {f.coupling_afferent} / {f.coupling_efferent}
                  </td>
                  <td className="px-3 py-3">
                    <RiskBadge level={f.risk_level} score={f.risk_score} />
                  </td>
                  <td className="px-3 py-3 text-slate-300">{f.security_score.toFixed(0)}/100</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {/* Drill-down modal */}
      {selectedFile && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="glass-card w-full max-w-4xl max-h-[88vh] overflow-y-auto p-6 space-y-5">
            <div className="flex items-start justify-between gap-4 border-b border-slate-700/60 pb-4">
              <div>
                <div className="flex items-center gap-2">
                  <Code2 className="w-5 h-5 text-primary-400" />
                  <h3 className="font-mono text-base font-bold text-slate-100">{selectedFile.relative_path}</h3>
                </div>
                <p className="text-xs text-slate-400 mt-1">
                  {selectedFile.language} · {selectedFile.loc} LOC · Cohesion {selectedFile.cohesion_score.toFixed(2)} ·
                  Unused imports: {selectedFile.unused_imports_count} · Dead code: {selectedFile.dead_code_count}
                </p>
              </div>
              <button onClick={() => setSelectedFile(null)} className="text-slate-400 hover:text-slate-100">
                <X className="w-5 h-5" />
              </button>
            </div>

            {selectedFile.ai_recommendation && (
              <div className="p-4 rounded-xl bg-violet-500/10 border border-violet-500/30 text-xs text-slate-200 whitespace-pre-wrap">
                <div className="flex items-center gap-1.5 font-semibold text-violet-300 mb-1.5">
                  <Cpu className="w-4 h-4" /> AI Modernization Recommendation
                </div>
                {selectedFile.ai_recommendation}
              </div>
            )}

            {unusedImports.length > 0 && (
              <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/25 text-xs text-amber-200">
                <span className="font-semibold inline-flex items-center gap-1">
                  <AlertTriangle className="w-3.5 h-3.5" /> Unused Imports:
                </span>{' '}
                {unusedImports.join(', ')}
              </div>
            )}

            {functionsDetail.length > 0 && (
              <div>
                <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-2">
                  Function-Level Metrics ({functionsDetail.length})
                </h4>
                <div className="overflow-x-auto border border-slate-700/60 rounded-xl">
                  <table className="w-full text-xs">
                    <thead className="bg-slate-900/60 text-slate-400">
                      <tr>
                        <th className="px-3 py-2 text-left">Function</th>
                        <th className="px-3 py-2 text-left">Lines</th>
                        <th className="px-3 py-2 text-left">LOC</th>
                        <th className="px-3 py-2 text-left">Cyclomatic</th>
                        <th className="px-3 py-2 text-left">Cognitive</th>
                        <th className="px-3 py-2 text-left">Nesting</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800">
                      {functionsDetail.map((fn, i) => (
                        <tr key={i}>
                          <td className="px-3 py-2 font-mono text-slate-200">{fn.name}()</td>
                          <td className="px-3 py-2 text-slate-400">{fn.start_line}-{fn.end_line}</td>
                          <td className="px-3 py-2 text-slate-300">{fn.loc}</td>
                          <td className="px-3 py-2 text-slate-300">{fn.cyclomatic_complexity}</td>
                          <td className="px-3 py-2 text-slate-300">{fn.cognitive_complexity}</td>
                          <td className="px-3 py-2 text-slate-300">{fn.nesting_depth}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            <div>
              <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-2">
                Source Preview {sourcePreview?.truncated ? '(first 400 lines)' : ''}
              </h4>
              {loadingSource ? (
                <div className="text-xs text-slate-400">Loading source...</div>
              ) : sourcePreview ? (
                <pre className="bg-slate-950/90 border border-slate-800 rounded-xl p-4 text-xs font-mono text-slate-200 overflow-x-auto max-h-80">
                  {sourcePreview.content.split('\n').map((line, i) => (
                    <div key={i} className="flex">
                      <span className="w-10 shrink-0 text-slate-600 select-none text-right pr-3">{i + 1}</span>
                      <span>{line}</span>
                    </div>
                  ))}
                </pre>
              ) : (
                <div className="text-xs text-slate-500">Source preview unavailable on disk.</div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
