import axios from 'axios';
import type {
  Project, ProjectList, SourceFile, FileList, FileSourcePreview,
  DashboardSummary, DependencyGraph, CallGraphOut, DebtSummary,
  SecuritySummary, MigrationRoadmap, AIRecommendationsResponse,
  ChatResponse, PRComparisonOut,
} from '../types';

const BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

export const api = axios.create({
  baseURL: `${BASE_URL}/api`,
  timeout: 120000,
});

api.interceptors.request.use((config) => {
  const token = localStorage.getItem('legacylens_token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      localStorage.removeItem('legacylens_token');
      localStorage.removeItem('legacylens_user');
      if (window.location.pathname !== '/login') {
        window.location.href = '/login';
      }
    }
    return Promise.reject(error);
  }
);

// ── Projects ───────────────────────────────────────────────────────────────

export const projectsApi = {
  list: () => api.get<ProjectList>('/projects').then(r => r.data),
  get: (id: string) => api.get<Project>(`/projects/${id}`).then(r => r.data),
  delete: (id: string) => api.delete(`/projects/${id}`).then(r => r.data),
  cancel: (id: string) => api.post(`/projects/${id}/cancel`).then(r => r.data),
  compare: (headId: string, baseId: string) =>
    api.get<PRComparisonOut>(`/projects/${headId}/compare/${baseId}`).then(r => r.data),
  getPrComment: (id: string) =>
    api.get<{ markdown: string }>(`/github/pr-comment/${id}`).then(r => r.data),

  eventsUrl: (projectId: string) => {
    const token = localStorage.getItem('legacylens_token') || '';
    return `${BASE_URL}/api/projects/${projectId}/events?token=${encodeURIComponent(token)}`;
  },

  uploadZip: (file: File, name?: string) => {
    const form = new FormData();
    form.append('file', file);
    if (name) form.append('name', name);
    return api.post<Project>('/projects/upload', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }).then(r => r.data);
  },

  cloneGithub: (url: string, name?: string, branch?: string, githubToken?: string) => {
    const form = new FormData();
    form.append('url', url);
    if (name) form.append('name', name);
    if (branch) form.append('branch', branch);
    if (githubToken) form.append('github_token', githubToken);
    return api.post<Project>('/projects/github', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }).then(r => r.data);
  },
};

// ── Analysis ───────────────────────────────────────────────────────────────

export const analysisApi = {
  getFiles: (
    projectId: string,
    params?: {
      language?: string;
      risk_level?: string;
      search?: string;
      sort_by?: string;
      order?: 'asc' | 'desc';
      limit?: number;
      offset?: number;
    }
  ) => api.get<FileList>(`/projects/${projectId}/files`, { params }).then(r => r.data),

  getFile: (projectId: string, fileId: string) =>
    api.get<SourceFile>(`/projects/${projectId}/files/${fileId}`).then(r => r.data),

  getFileSource: (projectId: string, fileId: string) =>
    api.get<FileSourcePreview>(`/projects/${projectId}/files/${fileId}/source`).then(r => r.data),

  getDashboard: (projectId: string) =>
    api.get<DashboardSummary>(`/projects/${projectId}/dashboard`).then(r => r.data),
};

// ── Graph ──────────────────────────────────────────────────────────────────

export const graphApi = {
  getGraph: (projectId: string) =>
    api.get<DependencyGraph>(`/projects/${projectId}/graph`).then(r => r.data),
  getCallGraph: (projectId: string) =>
    api.get<CallGraphOut>(`/projects/${projectId}/call-graph`).then(r => r.data),
};

// ── Debt ───────────────────────────────────────────────────────────────────

export const debtApi = {
  getDebt: (projectId: string) =>
    api.get<DebtSummary>(`/projects/${projectId}/debt`).then(r => r.data),
};

// ── Security ───────────────────────────────────────────────────────────────

export const securityApi = {
  getSecurity: (projectId: string) =>
    api.get<SecuritySummary>(`/projects/${projectId}/security`).then(r => r.data),
};

// ── Roadmap ────────────────────────────────────────────────────────────────

export const roadmapApi = {
  getRoadmap: (projectId: string) =>
    api.get<MigrationRoadmap>(`/projects/${projectId}/roadmap`).then(r => r.data),
};

// ── AI ─────────────────────────────────────────────────────────────────────

export const aiApi = {
  generateRecommendations: (projectId: string, apiKey?: string, provider?: string) =>
    api.post<AIRecommendationsResponse>(`/projects/${projectId}/recommendations`, {
      project_id: projectId,
      api_key: apiKey || '',
      provider: provider || 'openai',
    }).then(r => r.data),

  generateNarrative: (projectId: string, apiKey?: string, provider?: string) =>
    api.post<{ narrative: string }>(`/projects/${projectId}/roadmap-narrative`, {
      project_id: projectId,
      api_key: apiKey || '',
      provider: provider || 'openai',
    }).then(r => r.data),

  chat: (
    projectId: string,
    question: string,
    history: Array<{ role: string; content: string }>,
    apiKey?: string,
    provider?: string
  ) =>
    api.post<ChatResponse>(`/projects/${projectId}/chat`, {
      question,
      history,
      api_key: apiKey || '',
      provider: provider || 'openai',
    }).then(r => r.data),
};

// ── Export ─────────────────────────────────────────────────────────────────

export const exportApi = {
  exportReport: (
    projectId: string,
    format: 'pdf' | 'docx' | 'json' | 'sarif',
    apiKey?: string,
    provider?: string
  ) => {
    const token = localStorage.getItem('legacylens_token') || '';
    const params: Record<string, string> = { format };
    if (apiKey) params.api_key = apiKey;
    if (provider) params.provider = provider;
    if (token) params.token = token;
    return `${BASE_URL}/api/projects/${projectId}/export?${new URLSearchParams(params).toString()}`;
  },
  exportMetadata: (projectId: string) => {
    const token = localStorage.getItem('legacylens_token') || '';
    const params: Record<string, string> = {};
    if (token) params.token = token;
    return `${BASE_URL}/api/projects/${projectId}/export/metadata?${new URLSearchParams(params).toString()}`;
  },
};
