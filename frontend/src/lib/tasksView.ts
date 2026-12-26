import type { NextScope } from './api/types';
import { cleanTagScope } from './tagScope';

const statuses = ['unfinished', 'finished', 'abandoned', 'all'] as const;
const blockedFilters = ['all', 'blocked', 'unblocked'] as const;
const sortFields = ['score', 'finished_at', 'last_worked_at', 'due_date', 'created_at'] as const;
const sortDirections = ['desc', 'asc'] as const;

export type StatusFilter = (typeof statuses)[number];
export type BlockedFilter = (typeof blockedFilters)[number];
export type SortField = (typeof sortFields)[number];
export type SortDirection = (typeof sortDirections)[number];
export type TasksView = {
  status: StatusFilter;
  blocked: BlockedFilter;
  scope: NextScope;
  sortField: SortField;
  sortDirection: SortDirection;
};

// The first option is the default.
function oneOf<T>(options: readonly T[], value: unknown): T {
  return options.find((option) => option === value) ?? options[0];
}

export function cleanTasksView(value: Partial<TasksView> | null): TasksView {
  return {
    status: oneOf(statuses, value?.status),
    blocked: oneOf(blockedFilters, value?.blocked),
    scope: cleanTagScope(value?.scope ?? null),
    sortField: oneOf(sortFields, value?.sortField),
    sortDirection: oneOf(sortDirections, value?.sortDirection)
  };
}
