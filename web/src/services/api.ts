/**
 * Enterprise API Service
 * Centralized API client with auth, error handling, and retry logic
 */

import axios, { AxiosError, AxiosInstance, InternalAxiosRequestConfig } from 'axios';

const API_BASE = import.meta.env.VITE_API_BASE || '/api/v1';

class ApiService {
  private client: AxiosInstance;
  private refreshPromise: Promise<string> | null = null;

  constructor() {
    this.client = axios.create({
      baseURL: API_BASE,
      timeout: 30000,
      headers: {
        'Content-Type': 'application/json',
      },
      withCredentials: true,
    });

    this.setupInterceptors();
  }

  private setupInterceptors() {
    // Request interceptor - add auth token
    this.client.interceptors.request.use(
      (config: InternalAxiosRequestConfig) => {
        const accessToken = localStorage.getItem('access_token');
        if (accessToken && config.headers) {
          config.headers.Authorization = `Bearer ${accessToken}`;
        }
        return config;
      },
      (error) => Promise.reject(error)
    );

    // Response interceptor - handle 401 and token refresh
    this.client.interceptors.response.use(
      (response) => response,
      async (error: AxiosError) => {
        const originalRequest = error.config as InternalAxiosRequestConfig & { _retry?: boolean };

        if (error.response?.status === 401 && !originalRequest._retry) {
          originalRequest._retry = true;

          try {
            const newToken = await this.refreshAccessToken();
            if (originalRequest.headers) {
              originalRequest.headers.Authorization = `Bearer ${newToken}`;
            }
            return this.client(originalRequest);
          } catch {
            // Refresh failed - redirect to login
            this.clearAuth();
            window.location.href = '/login';
            return Promise.reject(error);
          }
        }

        return Promise.reject(error);
      }
    );
  }

  private async refreshAccessToken(): Promise<string> {
    if (this.refreshPromise) {
      return this.refreshPromise;
    }

    this.refreshPromise = (async () => {
      const refreshToken = localStorage.getItem('refresh_token');
      if (!refreshToken) throw new Error('No refresh token');

      const response = await axios.post(`${API_BASE}/auth/refresh`, { refresh_token: refreshToken });
      const { access_token, refresh_token } = response.data;

      localStorage.setItem('access_token', access_token);
      localStorage.setItem('refresh_token', refresh_token);

      return access_token;
    })();

    try {
      return await this.refreshPromise;
    } finally {
      this.refreshPromise = null;
    }
  }

  private clearAuth() {
    localStorage.removeItem('access_token');
    localStorage.removeItem('refresh_token');
    localStorage.removeItem('user');
    localStorage.removeItem('organization');
  }

  // Auth
  async login(email: string, password: string, orgId?: string) {
    const response = await this.client.post('/auth/login', { email, password, organization_id: orgId });
    const { access_token, refresh_token, user, organization } = response.data;

    localStorage.setItem('access_token', access_token);
    localStorage.setItem('refresh_token', refresh_token);
    localStorage.setItem('user', JSON.stringify(user));
    if (organization) localStorage.setItem('organization', JSON.stringify(organization));

    return response.data;
  }

  async register(data: { email: string; username: string; password: string; full_name?: string; org_name?: string }) {
    const response = await this.client.post('/auth/register', data);
    const { access_token, refresh_token, user, organization } = response.data;

    localStorage.setItem('access_token', access_token);
    localStorage.setItem('refresh_token', refresh_token);
    localStorage.setItem('user', JSON.stringify(user));
    if (organization) localStorage.setItem('organization', JSON.stringify(organization));

    return response.data;
  }

  async logout() {
    const refreshToken = localStorage.getItem('refresh_token');
    if (refreshToken) {
      try {
        await this.client.post('/auth/logout', { refresh_token: refreshToken });
      } catch {
        // Ignore logout errors
      }
    }
    this.clearAuth();
  }

  async verifyMfa(userId: string, code: string, method: string = 'totp') {
    const response = await this.client.post('/auth/mfa/verify', { user_id: userId, code, method });
    const { access_token, refresh_token, user } = response.data;

    localStorage.setItem('access_token', access_token);
    localStorage.setItem('refresh_token', refresh_token);
    localStorage.setItem('user', JSON.stringify(user));

    return response.data;
  }

  // Users
  async getCurrentUser() {
    const response = await this.client.get('/users/me');
    return response.data;
  }

  async updateProfile(data: Partial<User>) {
    const response = await this.client.patch('/users/me', data);
    localStorage.setItem('user', JSON.stringify(response.data));
    return response.data;
  }

  // Organizations
  async getOrganizations() {
    const response = await this.client.get('/organizations');
    return response.data;
  }

  async getOrganization(orgId: string) {
    const response = await this.client.get(`/organizations/${orgId}`);
    return response.data;
  }

  async createOrganization(data: { name: string; slug: string }) {
    const response = await this.client.post('/organizations', data);
    return response.data;
  }

  async updateOrganization(orgId: string, data: Partial<Organization>) {
    const response = await this.client.patch(`/organizations/${orgId}`, data);
    return response.data;
  }

  async getOrganizationMembers(orgId: string) {
    const response = await this.client.get(`/organizations/${orgId}/members`);
    return response.data;
  }

  async inviteMember(orgId: string, email: string, role: string) {
    const response = await this.client.post(`/organizations/${orgId}/members`, { email, role });
    return response.data;
  }

  async updateMemberRole(orgId: string, memberId: string, role: string) {
    const response = await this.client.patch(`/organizations/${orgId}/members/${memberId}`, { role });
    return response.data;
  }

  async removeMember(orgId: string, memberId: string) {
    const response = await this.client.delete(`/organizations/${orgId}/members/${memberId}`);
    return response.data;
  }

  // Projects
  async getProjects(orgId: string) {
    const response = await this.client.get(`/organizations/${orgId}/projects`);
    return response.data;
  }

  async createProject(orgId: string, data: { name: string; description?: string }) {
    const response = await this.client.post(`/organizations/${orgId}/projects`, data);
    return response.data;
  }

  async getProject(projectId: string) {
    const response = await this.client.get(`/projects/${projectId}`);
    return response.data;
  }

  // Conversations
  async getConversations(projectId?: string) {
    const params = projectId ? { project_id: projectId } : {};
    const response = await this.client.get('/conversations', { params });
    return response.data;
  }

  async createConversation(data: { project_id?: string; title?: string }) {
    const response = await this.client.post('/conversations', data);
    return response.data;
  }

  async getConversation(convId: string) {
    const response = await this.client.get(`/conversations/${convId}`);
    return response.data;
  }

  async updateConversation(convId: string, data: Partial<Conversation>) {
    const response = await this.client.patch(`/conversations/${convId}`, data);
    return response.data;
  }

  async deleteConversation(convId: string) {
    const response = await this.client.delete(`/conversations/${convId}`);
    return response.data;
  }

  // Chat/Completion
  async sendMessage(data: ChatRequest) {
    const response = await this.client.post('/chat', data, {
      timeout: 120000,
    });
    return response.data;
  }

  async streamMessage(data: ChatRequest, onChunk: (chunk: string) => void) {
    const response = await this.client.post('/chat/stream', data, {
      responseType: 'stream',
      timeout: 120000,
    });

    const reader = response.data.getReader();
    const decoder = new TextDecoder();

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      const chunk = decoder.decode(value);
      const lines = chunk.split('\n');

      for (const line of lines) {
        if (line.startsWith('data: ')) {
          try {
            const parsed = JSON.parse(line.slice(6));
            if (parsed.token) onChunk(parsed.token);
            if (parsed.done) return parsed;
          } catch {
            // Ignore parse errors
          }
        }
      }
    }
  }

  // Memory
  async searchMemory(query: string, options?: { project_id?: string; limit?: number }) {
    const response = await this.client.post('/memory/search', { query, ...options });
    return response.data;
  }

  async getMemoryStats() {
    const response = await this.client.get('/memory/stats');
    return response.data;
  }

  // Tools
  async getTools() {
    const response = await this.client.get('/tools');
    return response.data;
  }

  async executeTool(toolId: string, params: Record<string, any>) {
    const response = await this.client.post(`/tools/${toolId}/execute`, params);
    return response.data;
  }

  // Admin
  async getAdminStats() {
    const response = await this.client.get('/admin/stats');
    return response.data;
  }

  async getAdminUsers(params?: { page?: number; limit?: number; search?: string }) {
    const response = await this.client.get('/admin/users', { params });
    return response.data;
  }

  async getAdminOrganizations(params?: { page?: number; limit?: number; search?: string }) {
    const response = await this.client.get('/admin/organizations', { params });
    return response.data;
  }

  async getAuditLogs(params?: { org_id?: string; user_id?: string; action?: string; limit?: number }) {
    const response = await this.client.get('/admin/audit', { params });
    return response.data;
  }
}

// Type definitions
interface User {
  id: string;
  email: string;
  username: string;
  full_name?: string;
  avatar_url?: string;
  is_active: boolean;
  is_verified: boolean;
  mfa_enabled: boolean;
  created_at: string;
  last_login_at?: string;
}

interface Organization {
  id: string;
  name: string;
  slug: string;
  description?: string;
  logo_url?: string;
  owner_id: string;
  plan: string;
  max_users: number;
  max_projects: number;
  settings: Record<string, any>;
  created_at: string;
  is_active: boolean;
}

interface Conversation {
  id: string;
  project_id?: string;
  title: string;
  visibility: string;
  owner_id: string;
  created_at: string;
  updated_at: string;
}

interface ChatRequest {
  message: string;
  model?: string;
  session_id?: string;
  image_urls?: string[];
  temperature?: number;
  max_tokens?: number;
  stream?: boolean;
}

export const api = new ApiService();
export default api;