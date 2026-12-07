import type { Language, Message } from '../i18n';

export interface User {
  language: Language;
  id: number;
  email: string;
  display_name: string;
  created_at: string;
}

export interface EmailStatus {
  verified: boolean;
  pending_email: string | null;
}

export interface PersonalAccessToken {
  id: number;
  name: string;
  permissions: string[];
  created_at: string;
  expires_at: string;
}

export interface TagSummary {
  id: number;
  name: string;
  display_name: string;
  color: string | null;
  score_value: number;
}

export interface Tag extends TagSummary {
  description: string | null;
  direct_task_count: number;
  parents: TagSummary[];
  children: TagSummary[];
  ancestors: TagSummary[];
}

export interface TagMergePreview {
  source_tag_id: number;
  destination_tag_id: number;
  task_assignments: number;
  parent_relationships: number;
  child_relationships: number;
}

export interface Block {
  id: number;
  reason: string | null;
  blocking_task_id: number | null;
  blocking_task: TaskSummary | null;
  blocked_at: string;
  unblocked_at: string | null;
}

export interface TaskSummary {
  id: number;
  title: string;
  finished_at: string | null;
  abandoned_at: string | null;
  abandoned_by_task_id: number | null;
  unfinished_descendant_count: number;
}

export interface Task {
  id: number;
  user_id: number;
  title: string;
  description: string | null;
  priority: number;
  due_date: string | null;
  last_worked_at: string | null;
  finished_at: string | null;
  abandoned_at: string | null;
  abandoned_by_task_id: number | null;
  parent_task_id: number | null;
  parent_task: TaskSummary | null;
  unfinished_descendant_count: number;
  created_at: string;
  updated_at: string;
  score: number;
  scoring_warning: Message | null;
  ranking_score: number;
  ranking_source_task_id: number | null;
  ranking_source_score: number | null;
  direct_tags: TagSummary[];
  inherited_tags: TagSummary[];
  current_block: Block | null;
  active_blocks: Block[];
  blocking_history: Block[];
  blocks_tasks: TaskSummary[];
  subtasks: TaskSummary[];
}

export interface TaskInput {
  title: string;
  description: string | null;
  priority: number;
  due_date: string | null;
  last_worked_at: string | null;
  parent_task_id: number | null;
  tag_ids: number[];
}

export interface MarkdownReference {
  kind: 'task' | 'tag';
  id: number;
  label: string | null;
  paths: string[];
}

export interface PomodoroSettings {
  focus_minutes: number;
  short_break_minutes: number;
  long_break_minutes: number;
  short_breaks_before_long: number;
  alert_mode: 'notification' | 'alarm';
}

export type PomodoroPhase = 'focus' | 'short-break' | 'long-break';
export type PomodoroState = 'ready' | 'running' | 'ringing';

export interface NextScope {
  include_tag_ids: number[];
  exclude_tag_ids: number[];
  tag_match: 'all' | 'any';
}

export interface PomodoroSession {
  tag_id: number | null;
  task_id: number | null;
  scope: NextScope;
  phase: PomodoroPhase;
  state: PomodoroState;
  short_breaks_taken: number;
  ends_at: string | null;
  server_now: string;
}

export interface NotificationSettings {
  push_configured: boolean;
  vapid_public_key: string | null;
  timezone: string | null;
  subscription_count: number;
  endpoint_hashes: string[];
}

export type NotificationKind = 'due' | 'unblocked' | 'unblocked_due' | 'unblocked_overdue';

export interface NotificationItem {
  id: number;
  kind: NotificationKind;
  task_id: number | null;
  task_title: string;
  extra_count: number;
  created_at: string;
  read_at: string | null;
}

export interface NotificationList {
  unread_count: number;
  items: NotificationItem[];
}
