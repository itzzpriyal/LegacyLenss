import { useState } from 'react';
import { Send, Bot, User, Sparkles, Database, Wrench } from 'lucide-react';
import type { ChatCitation } from '../../types';
import { aiApi } from '../../api/client';

interface Message {
  role: 'user' | 'assistant';
  content: string;
  citations?: ChatCitation[];
  tools_used?: string[];
  provider_used?: string;
}

interface Props {
  projectId: string;
  apiKey?: string;
  provider?: string;
}

const STARTER_QUESTIONS = [
  'Which files have the highest migration risk and why?',
  'Summarize all critical security findings and CWEs.',
  'Are there circular dependencies or tight coupling issues?',
  'What should we refactor in Phase 1?',
];

function renderFormattedContent(text: string) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, i) => {
    if (part.startsWith('**') && part.endsWith('**')) {
      return <strong key={i} className="font-semibold text-slate-100">{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith('`') && part.endsWith('`')) {
      return (
        <code key={i} className="px-1.5 py-0.5 rounded bg-slate-900/90 text-primary-300 font-mono text-xs">
          {part.slice(1, -1)}
        </code>
      );
    }
    return <span key={i}>{part}</span>;
  });
}

export default function ChatAssistant({ projectId, apiKey, provider }: Props) {
  const [messages, setMessages] = useState<Message[]>([
    {
      role: 'assistant',
      content:
        'Ask me anything about this repository. I retrieve grounded evidence from static analysis metrics, security findings, dependency graphs, and RAG embeddings without transmitting raw source code.',
    },
  ]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);

  const send = async (text?: string) => {
    const q = (text ?? input).trim();
    if (!q || loading) return;
    setInput('');
    const nextHistory = [...messages, { role: 'user' as const, content: q }];
    setMessages(nextHistory);
    setLoading(true);
    try {
      const res = await aiApi.chat(
        projectId,
        q,
        nextHistory.map(m => ({ role: m.role, content: m.content })),
        apiKey,
        provider
      );
      setMessages(prev => [
        ...prev,
        {
          role: 'assistant',
          content: res.answer,
          citations: res.citations,
          tools_used: res.tools_used,
          provider_used: res.provider_used,
        },
      ]);
    } catch {
      setMessages(prev => [
        ...prev,
        { role: 'assistant', content: 'Failed to reach AI assistant. Please try again.' },
      ]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="glass-card p-6 flex flex-col h-[640px]">
      <div className="flex items-center justify-between pb-4 border-b border-slate-700/50">
        <div className="flex items-center gap-2.5">
          <div className="w-9 h-9 rounded-xl bg-violet-500/15 border border-violet-500/30 flex items-center justify-center">
            <Sparkles className="w-5 h-5 text-violet-400" />
          </div>
          <div>
            <h2 className="text-lg font-bold text-slate-100">AI Repository Assistant</h2>
            <p className="text-xs text-slate-400">RAG + Metric Tool Calling (Privacy-First Metrics Mode)</p>
          </div>
        </div>
      </div>

      <div className="flex flex-wrap gap-2 py-3 border-b border-slate-800">
        {STARTER_QUESTIONS.map(q => (
          <button
            key={q}
            onClick={() => send(q)}
            disabled={loading}
            className="text-xs px-3 py-1.5 rounded-lg bg-slate-800/80 hover:bg-slate-700/80 text-slate-300 border border-slate-700/60 transition"
          >
            {q}
          </button>
        ))}
      </div>

      <div className="flex-1 overflow-y-auto py-4 space-y-4 pr-1">
        {messages.map((m, idx) => (
          <div key={idx} className={`flex gap-3 ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
            {m.role === 'assistant' && (
              <div className="w-8 h-8 rounded-lg bg-primary-500/15 border border-primary-500/30 flex items-center justify-center shrink-0">
                <Bot className="w-4 h-4 text-primary-400" />
              </div>
            )}
            <div
              className={`max-w-[82%] rounded-2xl px-4 py-3 text-sm whitespace-pre-wrap ${
                m.role === 'user'
                  ? 'bg-primary-600/30 border border-primary-500/40 text-slate-100'
                  : 'bg-slate-800/70 border border-slate-700/60 text-slate-200'
              }`}
            >
              {renderFormattedContent(m.content)}

              {m.tools_used && m.tools_used.length > 0 && (
                <div className="mt-3 pt-2 border-t border-slate-700/50 flex flex-wrap items-center gap-1.5">
                  <Wrench className="w-3 h-3 text-slate-400" />
                  {m.tools_used.map(t => (
                    <span key={t} className="text-[11px] px-2 py-0.5 rounded bg-slate-900/70 text-slate-300 font-mono">
                      {t}
                    </span>
                  ))}
                  {m.provider_used && (
                    <span className="text-[11px] text-slate-500 ml-auto">via {m.provider_used}</span>
                  )}
                </div>
              )}

              {m.citations && m.citations.length > 0 && (
                <div className="mt-2 pt-2 border-t border-slate-700/40 space-y-1">
                  <div className="flex items-center gap-1 text-[11px] text-slate-400 font-medium">
                    <Database className="w-3 h-3" /> Grounded Citations ({m.citations.length})
                  </div>
                  {m.citations.slice(0, 3).map(c => (
                    <div key={c.chunk_id} className="text-[11px] text-slate-400 bg-slate-900/60 rounded px-2 py-1 truncate">
                      [{c.chunk_type}] {c.content}
                    </div>
                  ))}
                </div>
              )}
            </div>
            {m.role === 'user' && (
              <div className="w-8 h-8 rounded-lg bg-slate-700/70 flex items-center justify-center shrink-0">
                <User className="w-4 h-4 text-slate-200" />
              </div>
            )}
          </div>
        ))}
        {loading && (
          <div className="text-xs text-slate-400 animate-pulse pl-11">
            Querying RAG index and static analysis tools...
          </div>
        )}
      </div>

      <form
        onSubmit={e => {
          e.preventDefault();
          send();
        }}
        className="pt-3 border-t border-slate-700/50 flex gap-2"
      >
        <input
          value={input}
          onChange={e => setInput(e.target.value)}
          placeholder="Ask about risks, security CWEs, dependencies, or refactoring..."
          className="flex-1 bg-slate-900/80 border border-slate-700 rounded-xl px-4 py-2.5 text-sm text-slate-100 placeholder-slate-500 focus:outline-none focus:border-primary-500"
        />
        <button
          type="submit"
          disabled={loading || !input.trim()}
          className="btn-primary px-4 py-2.5 flex items-center gap-2 disabled:opacity-50"
        >
          <Send className="w-4 h-4" />
          Ask
        </button>
      </form>
    </div>
  );
}
