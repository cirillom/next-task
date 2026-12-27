import { request } from './client';

export interface AiSettings {
  provider: 'gemini' | 'openai' | 'anthropic' | 'ollama';
  name: string;
  active: boolean;
  configured: boolean;
  masked_key: string | null;
  model: string | null;
  server: string | null;
  servers: string[];
}

export interface AiModel {
  id: string;
  name: string;
}

export interface TextToTaskDraft {
  title: string;
  description: string | null;
  priority: number;
  due_date: string | null;
  parent_task_id: number | null;
  existing_tag_ids: number[];
  new_tag_names: string[];
  model: string;
}

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  body: body === undefined ? undefined : JSON.stringify(body)
});

type Provider = AiSettings['provider'];

export const aiApi = {
  settings: () => request<AiSettings[]>('/api/integrations'),
  save: (provider: Provider, connection: { api_key: string } | { server: string }) =>
    request<AiSettings>(`/api/integrations/${provider}`, json('PUT', connection)),
  activate: (provider: Provider) =>
    request<AiSettings>(`/api/integrations/${provider}/activate`, json('POST')),
  models: (provider: Provider) => request<AiModel[]>(`/api/integrations/${provider}/models`),
  saveModel: (provider: Provider, model: string) =>
    request<AiSettings>(`/api/integrations/${provider}/model`, json('PUT', { model })),
  remove: (provider: Provider) => request<AiSettings>(`/api/integrations/${provider}`, json('DELETE')),
  taskDraft: (text: string) =>
    request<TextToTaskDraft>(
      '/api/task-drafts/from-text',
      json('POST', { text })
    )
};
