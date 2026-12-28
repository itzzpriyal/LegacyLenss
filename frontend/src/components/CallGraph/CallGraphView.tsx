import { useMemo } from 'react';
import ReactFlow, { Background, Controls, MarkerType, type Edge, type Node } from 'reactflow';
import dagre from 'dagre';
import 'reactflow/dist/style.css';
import { Info } from 'lucide-react';
import type { CallGraphOut } from '../../types';

interface Props {
  data: CallGraphOut;
}

export default function CallGraphView({ data }: Props) {
  const { nodes, edges } = useMemo(() => {
    const g = new dagre.graphlib.Graph();
    g.setDefaultEdgeLabel(() => ({}));
    g.setGraph({ rankdir: 'LR', nodesep: 40, ranksep: 90 });

    const rfNodes: Node[] = data.nodes.map(n => {
      g.setNode(n.id, { width: 200, height: 64 });
      const highCC = n.cyclomatic_complexity >= 10;
      return {
        id: n.id,
        position: { x: 0, y: 0 },
        data: {
          label: (
            <div className="text-left">
              <div className="font-mono text-xs font-bold text-slate-100 truncate">{n.function_name}()</div>
              <div className="text-[10px] text-slate-400 truncate">{n.file_path}</div>
              <div className="text-[10px] text-slate-300 mt-0.5">
                CC {n.cyclomatic_complexity} · Cog {n.cognitive_complexity} · {n.loc}L
              </div>
            </div>
          ),
        },
        style: {
          width: 200,
          background: highCC ? 'rgba(239, 68, 68, 0.14)' : 'rgba(30, 41, 59, 0.92)',
          border: highCC ? '1px solid rgba(239, 68, 68, 0.5)' : '1px solid rgba(99, 102, 241, 0.35)',
          borderRadius: 10,
          padding: '8px 10px',
        },
      };
    });

    const rfEdges: Edge[] = data.edges.map(e => {
      g.setEdge(e.source, e.target);
      return {
        id: e.id,
        source: e.source,
        target: e.target,
        label: `L${e.line}`,
        style: {
          stroke: e.resolution === 'cross_file' ? '#a855f7' : '#38bdf8',
          strokeWidth: 1.5,
        },
        labelStyle: { fill: '#94a3b8', fontSize: 10 },
        markerEnd: { type: MarkerType.ArrowClosed, color: e.resolution === 'cross_file' ? '#a855f7' : '#38bdf8' },
      };
    });

    dagre.layout(g);
    const positioned = rfNodes.map(n => {
      const pos = g.node(n.id);
      return { ...n, position: { x: (pos?.x || 0) - 100, y: (pos?.y || 0) - 32 } };
    });

    return { nodes: positioned, edges: rfEdges };
  }, [data]);

  return (
    <div className="space-y-4">
      <div className="glass-card p-4 border-l-4 border-amber-500/70">
        <div className="flex items-start gap-2.5 text-xs text-slate-300">
          <Info className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
          <div>
            <span className="font-semibold text-amber-300">Static Call Graph Limitations:</span>
            <ul className="list-disc ml-4 mt-1 space-y-0.5 text-slate-400">
              {data.limitations.map((lim, i) => (
                <li key={i}>{lim}</li>
              ))}
            </ul>
          </div>
        </div>
      </div>

      <div className="glass-card h-[560px] overflow-hidden">
        {nodes.length === 0 ? (
          <div className="h-full flex items-center justify-center text-slate-400 text-sm">
            No function call edges detected in this project.
          </div>
        ) : (
          <ReactFlow nodes={nodes} edges={edges} fitView>
            <Background color="#334155" gap={18} />
            <Controls position="top-right" />
          </ReactFlow>
        )}
      </div>
    </div>
  );
}
