import { writable } from 'svelte/store';

export type UndoAction = 'finish' | 'abandon' | 'delete';

/** The latest action the user can still undo, shown by UndoToast. */
export const undoable = writable<{ action: UndoAction; id: number; title: string } | null>(null);
