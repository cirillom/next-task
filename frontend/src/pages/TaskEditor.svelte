<script lang="ts">
  import TaskAction from '../lib/components/TaskAction.svelte';
  import { t, text, errorMessage, type Message } from '../lib/i18n';
  import { createEventDispatcher, onMount } from 'svelte';
  import { dialog, confirmClose } from '../lib/keyboard';
  import { api } from '../lib/api/client';
  import { formatDateTime, localDateTime } from '../lib/format';
  import type { Task, TaskInput, TaskSummary } from '../lib/api/types';
  import BlockTaskModal from '../lib/components/BlockTaskModal.svelte';
  import TaskCompletionDialog from '../lib/components/TaskCompletionDialog.svelte';
  import TaskForm from '../lib/components/TaskForm.svelte';
  import TaskAbandonment from '../lib/components/TaskAbandonment.svelte';

  export let taskId = 0;
  export let initialTitle = '';
  export let initialParentTaskId = 0;
  export let initialBlockerTitle = '';
  export let undoVersion = 0;
  const dispatch = createEventDispatcher<{
    close: void;
    saved: Task;
    changed: Task;
    deleted: number;
    openTask: number;
  }>();

  let task: Task | null = null;
  let originalDescription: string | null = null;
  let loading = true;
  let busy = false;
  let blockModalOpen = false;
  let completionTarget: TaskSummary | null = null;
  let error: Message = '';
  let form: TaskForm;
  let dismissing = false;
  function cancel() { confirmClose(!!form?.isDirty(), () => dispatch('close'), busy || dismissing); }
  async function close(next: () => void = () => dispatch('close')) {
    if (loading || busy || dismissing) return;
    dismissing = true;
    try {
      if (!form?.isDirty() && (taskId || !form?.hasContent())) { next(); return; }
      const input = await form?.dismissalInput();
      if (!input) return;
      busy = true;
      error = '';
      const {priority: _priority, ...draftInput} = input;
      const saved = taskId
        ? await api.updateTask(taskId, {...(isDraft ? draftInput : input), expected_description: originalDescription})
        : await api.createDraft(draftInput);
      dispatch('changed', saved);
      next();
    } catch (reason) {
      error = errorMessage(reason, 'ui.taskEditor.couldNotSaveTask');
    } finally { busy = false; dismissing = false; }
  }
  let nestedIntent: 'parent' | 'child' | 'blocks' | 'blocker' | null = null;
  let nestedTitle = '';

  $: isDraft = task?.priority === 0;

  function taskSummary(item: Task): TaskSummary {
    return {
      id: item.id,
      title: item.title,
      finished_at: item.finished_at,
      abandoned_at: item.abandoned_at,
      abandoned_by_task_id: item.abandoned_by_task_id,
      unfinished_descendant_count: item.unfinished_descendant_count
    };
  }

  onMount(async () => {
    if (!taskId) {
      loading = false;
      return;
    }

    try {
      task = await api.task(taskId);
      originalDescription = task.description;
    } catch (reason) {
      error = errorMessage(reason, 'ui.taskEditor.couldNotLoadTask');
    } finally {
      loading = false;
      if (initialBlockerTitle && task) {
        nestedIntent = 'blocker';
        nestedTitle = initialBlockerTitle;
      }
    }
  });

  async function save(input: TaskInput) {
    busy = true;
    error = '';
    try {
      const saved = taskId
        ? await api.updateTask(taskId, { ...input, expected_description: originalDescription })
        : await api.createTask(input);
      dispatch('saved', saved);
    } catch (reason) {
      error = errorMessage(reason, 'ui.taskEditor.couldNotSaveTask');
    } finally {
      busy = false;
    }
  }

  async function saveDraft(input: TaskInput) {
    if (!taskId) return;
    busy = true;
    error = '';
    try {
      const { priority: _priority, ...draftInput } = input;
      const saved = await api.updateTask(taskId, { ...draftInput, expected_description: originalDescription });
      dispatch('saved', saved);
    } catch (reason) {
      error = errorMessage(reason, 'ui.taskEditor.couldNotSaveDraft');
    } finally {
      busy = false;
    }
  }

  async function remove() {
    if (!task) return;
    busy = true;
    try {
      await api.deleteTask(task.id, task.title);
      dispatch('deleted', task.id);
    } catch (reason) {
      error = errorMessage(reason, 'ui.taskEditor.couldNotDeleteTask');
      busy = false;
    }
  }

  async function runTaskAction(action: () => Promise<Task>, fallbackMessage: string) {
    busy = true;
    error = '';
    try {
      const updated = await action();
      task = updated;
      dispatch('changed', updated);
    } catch (reason) {
      error = errorMessage(reason, fallbackMessage);
    } finally {
      busy = false;
    }
  }

  async function runBlockingAction(action: () => Promise<Task>, fallbackMessage: string) {
    busy = true;
    error = '';
    try {
      const updated = await action();
      task = updated;
      dispatch('changed', updated);
      blockModalOpen = false;
    } catch (reason) {
      error = errorMessage(reason, fallbackMessage);
    } finally {
      busy = false;
    }
  }

  async function finishTarget(target: TaskSummary) {
    if (!task) return;
    busy = true;
    error = '';
    try {
      if (target.id === task.id) {
        task = await api.finishTask(task.id);
      } else {
        await api.finishTask(target.id);
        task = await api.task(task.id);
      }
      completionTarget = null;
      dispatch('changed', task);
    } catch (reason) {
      error = errorMessage(reason, 'ui.nextTaskCard.couldNotFinishTask');
    } finally {
      busy = false;
    }
  }

  function toggleFinished() {
    if (!task) return;
    if (task.finished_at) {
      void runTaskAction(() => api.reopenTask(task!.id), 'ui.taskEditor.couldNotReopenTask');
      return;
    }

    const target = taskSummary(task);
    if (target.unfinished_descendant_count > 0) completionTarget = target;
    else void finishTarget(target);
  }

  async function toggleSubtask(subtask: TaskSummary) {
    if (!task) return;
    if (!subtask.finished_at && subtask.unfinished_descendant_count > 0) {
      completionTarget = subtask;
      return;
    }
    if (!subtask.finished_at) {
      await finishTarget(subtask);
      return;
    }

    busy = true;
    error = '';
    try {
      await api.reopenTask(subtask.id);
      task = await api.task(task.id);
      dispatch('changed', task);
    } catch (reason) {
      error = errorMessage(reason, 'ui.taskEditor.couldNotReopenSubtask');
    } finally {
      busy = false;
    }
  }

  function block(request: { reason?: string; blocking_task_id?: number; unblocked_at?: string | null }) {
    if (!task) return;
    void runBlockingAction(
      () => api.blockTask(task!.id, request),
      'ui.nextTaskCard.couldNotBlockTask'
    );
  }

  function unblock(blockId: number) {
    if (!task) return;
    void runBlockingAction(() => api.unblockOne(task!.id, blockId), 'ui.focus.couldNotUnblockTask');
  }

  async function refreshTask() {
    if (task) {
      task = await api.task(task.id);
      dispatch('changed', task);
    }
    await form?.refreshRelatedTasks();
  }

  // An undo elsewhere may have changed this task; reload it without touching unsaved edits.
  let seenUndoVersion = undoVersion;
  $: if (undoVersion !== seenUndoVersion) {
    seenUndoVersion = undoVersion;
    void refreshTask().catch((reason) => (error = errorMessage(reason, 'ui.taskEditor.couldNotLoadTask')));
  }

  async function attachChild(child: TaskSummary) {
    if (!task) return;
    try {
      const existing = await api.task(child.id);
      if (existing.parent_task_id && existing.parent_task_id !== task.id &&
        !window.confirm($t('ui.taskEditor.moveFromItsCurrentParentTo', { value1: child.title, value2: task.title }))) return;
      await setChildParent(child, task.id);
    } catch (reason) {
      error = errorMessage(reason, 'ui.taskEditor.couldNotAttachChildTask');
    }
  }

  async function setChildParent(child: TaskSummary, parentId: number | null) {
    busy = true;
    error = '';
    try {
      await api.updateTask(child.id, { parent_task_id: parentId });
      await refreshTask();
    } catch (reason) {
      error = errorMessage(reason, 'ui.taskEditor.couldNotUpdateChildTask');
    } finally {
      busy = false;
    }
  }

  async function blockTarget(target: TaskSummary) {
    if (!task) return;
    try {
      await api.blockTask(target.id, { blocking_task_id: task.id });
      await refreshTask();
    } catch (reason) {
      error = errorMessage(reason, 'ui.nextTaskCard.couldNotBlockTask');
    }
  }

  async function nestedSaved(created: Task) {
    const intent = nestedIntent;
    nestedIntent = null;
    try {
      if (intent === 'parent') {
        form.selectCreatedParent(created);
        if (task) await api.updateTask(task.id, { parent_task_id: created.id });
      } else if (intent === 'blocks' && task) {
        await api.blockTask(created.id, { blocking_task_id: task.id });
      } else if (intent === 'blocker' && task) {
        await api.blockTask(task.id, { blocking_task_id: created.id });
        blockModalOpen = false;
      }
      await refreshTask();
    } catch (reason) {
      error = errorMessage(reason, 'ui.taskEditor.couldNotConnectTask');
    }
  }

  function reblock(request: { unblocked_at: string | null }) {
    if (!task) return;
    void runBlockingAction(
      () => api.reblockTask(task!.id, request.unblocked_at),
      'ui.nextTaskCard.couldNotReblockTask'
    );
  }

  async function deleteBlock(blockId: number) {
    if (!task) return;
    busy = true;
    error = '';
    try {
      const updated = await api.deleteBlock(task.id, blockId);
      task = updated;
      dispatch('changed', updated);
    } catch (reason) {
      error = errorMessage(reason, 'ui.nextTaskCard.couldNotDeleteBlockingReason');
    } finally {
      busy = false;
    }
  }
</script>

<div class="modal-backdrop" role="presentation" on:click|self={() => close()}>
  <div use:dialog={{close: () => {void close();}, submit: () => form?.requestSubmit(), busy: busy || dismissing, navigate: (next) => {void close(next);}}} class="task-editor" role="dialog" aria-modal="true" aria-labelledby="task-editor-title">
    <header class="editor-header">
      <div class="editor-heading-copy">
        <p class="eyebrow">{isDraft ? $t('ui.drafts.editDraft') : taskId ? $t('ui.quickCapture.taskDetails') : $t('ui.quickCapture.createTask')}</p>
        <h1 id="task-editor-title" class="editor-title">
          {#if taskId}<span class="header-task-id">#{taskId}</span>{/if}
          <span>{taskId ? task?.title || $t('ui.taskEditor.task') : $t('ui.app.newTask')}</span>
        </h1>
      </div>
      <div class="editor-header-actions">
        {#if task}
          {#if task.abandoned_by_task_id}<span class="abandoned-badge" title={task.abandoned_at ? formatDateTime(task.abandoned_at) : undefined}>{$t('ui.taskAbandonment.abandoned')}</span>{/if}
          {#if task.abandoned_by_task_id === task.id}
            <TaskAbandonment {task} disabled={busy} on:abandon={() => void runTaskAction(() => api.abandonTask(task!.id), 'ui.taskAbandonment.couldNotAbandonTask')} on:restore={() => void runTaskAction(() => api.restoreTask(task!.id), 'ui.taskAbandonment.couldNotRestoreTask')} on:open={(event) => dispatch('openTask', event.detail)} />
          {:else if !isDraft && !task.abandoned_by_task_id}
            <TaskAction icon={task.finished_at ? 'reopen' : 'finish'} label={task.finished_at ? $t('ui.taskCard.reopen') : $t('ui.nextTaskCard.finish')} className="finish-action" disabled={busy} on:click={toggleFinished} />
            <TaskAbandonment {task} disabled={busy} on:abandon={() => void runTaskAction(() => api.abandonTask(task!.id), 'ui.taskAbandonment.couldNotAbandonTask')} on:restore={() => void runTaskAction(() => api.restoreTask(task!.id), 'ui.taskAbandonment.couldNotRestoreTask')} on:open={(event) => dispatch('openTask', event.detail)} />
            <TaskAction icon="block" label={task.current_block ? $t('ui.taskCard.manageBlocks') : $t('ui.nextTaskCard.block')} className="quick-action block-action" disabled={busy} active={!!task.current_block} on:click={() => (blockModalOpen = true)} />
          {/if}
          <button
            type="button"
            class="header-icon delete-icon"
            aria-label={$t('ui.taskEditor.deleteTask')}
            title={$t('ui.taskEditor.deleteTask')}
            disabled={busy}
            on:click={remove}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16" /><path d="M9 7V4h6v3" /><path d="m7 7 1 13h8l1-13" /><path d="M10 11v5M14 11v5" /></svg>
          </button>
        {/if}
        <button class="header-icon close-icon" aria-label={$t('ui.blockTaskModal.close')} title={$t('ui.blockTaskModal.close')} on:click={() => close()}>×</button>
      </div>
    </header>

    {#if loading}
      <p class="empty">{$t('ui.taskEditor.loadingEditor')}</p>
    {:else if taskId && !task}
      {#if error}<p class="error" role="alert">{$text(error)}</p>{/if}
    {:else}
      {#if isDraft}
        <p class="notice draft-notice">{$t('ui.taskEditor.youCanKeepEditingThisDraftOrSave')}</p>
      {/if}
      {#if task?.abandoned_by_task_id && task.abandoned_by_task_id !== task.id}
        <TaskAbandonment {task} disabled={busy} on:abandon={() => void runTaskAction(() => api.abandonTask(task!.id), 'ui.taskAbandonment.couldNotAbandonTask')} on:restore={() => void runTaskAction(() => api.restoreTask(task!.id), 'ui.taskAbandonment.couldNotRestoreTask')} on:open={(event) => dispatch('openTask', event.detail)} />
      {/if}
      <TaskForm
        bind:this={form}
        {taskId}
        initialTitle={task?.title || initialTitle}
        initialDescription={task ? task.description : ''}
        initialPriority={isDraft ? 1 : task?.priority || 1}
        initialDueDate={task?.due_date || ''}
        initialLastWorked={task?.last_worked_at ? localDateTime(task.last_worked_at) : ''}
        initialParentTaskId={task?.parent_task_id || initialParentTaskId}
        initialTagIds={task?.direct_tags.map((item) => item.id) || []}
        taskDetails={task}
        {busy}
        {error}
        submitLabel={isDraft ? $t('ui.taskEditor.saveAsTask') : taskId ? $t('ui.taskForm.saveTask') : $t('ui.quickCapture.createTask')}
        busyLabel={isDraft ? $t('ui.aiSettings.saving') : taskId ? $t('ui.aiSettings.saving') : $t('ui.quickCapture.creating')}
        draftSubmitLabel={isDraft ? $t('ui.quickCapture.saveDraft') : ''}
        on:cancel={cancel}
        on:openTask={(event) => dispatch('openTask', event.detail)}
        on:toggleSubtask={(event) => void toggleSubtask(event.detail)}
        on:createRelated={(event) => { nestedIntent = event.detail.kind; nestedTitle = event.detail.title; }}
        on:attachChild={(event) => void attachChild(event.detail)}
        on:detachChild={(event) => void setChildParent(event.detail, null)}
        on:blockTarget={(event) => void blockTarget(event.detail)}
        on:draft={(event) => saveDraft(event.detail)}
        on:submit={(event) => save(event.detail)}
      />
    {/if}
  </div>
</div>

{#if task && blockModalOpen}
  <BlockTaskModal
    taskId={task.id}
    taskTitle={task.title}
    history={task.blocking_history}
    {busy}
    on:close={() => (blockModalOpen = false)}
    on:block={(event) => block(event.detail)}
    on:unblock={(event) => unblock(event.detail)}
    on:createTask={(event) => { blockModalOpen = false; nestedIntent = 'blocker'; nestedTitle = event.detail; }}
    on:openTask={(event) => dispatch('openTask', event.detail)}
    on:reblock={(event) => reblock(event.detail)}
    on:deleteBlock={(event) => deleteBlock(event.detail)}
  />
{/if}

{#if nestedIntent}
  <svelte:self initialTitle={nestedTitle} initialParentTaskId={nestedIntent === 'child' ? taskId : 0} on:saved={(event) => void nestedSaved(event.detail)} on:close={() => (nestedIntent = null)} on:changed={(event) => dispatch('changed', event.detail)} on:openTask={(event) => dispatch('openTask', event.detail)} />
{/if}

{#if completionTarget}
  <TaskCompletionDialog
    taskId={completionTarget.id}
    taskTitle={completionTarget.title}
    {busy}
    on:close={() => (completionTarget = null)}
    on:confirm={() => void finishTarget(completionTarget!)}
  />
{/if}

<style>
  .task-editor {
    width: min(100%, 60rem);
    padding: 1rem;
  }

  .editor-header {
    top: -1rem;
    align-items: center;
    margin: -1rem -1rem .8rem;
    padding: .8rem 1rem .7rem;
  }

  .draft-notice { margin: 0 0 .65rem; }
  .editor-heading-copy { min-width: 0; }
  .editor-header .eyebrow { margin-bottom: .25rem; }
  .editor-header h1 { font-size: 1.65rem; }

  .editor-title {
    display: flex;
    min-width: 0;
    align-items: baseline;
    gap: .5rem;
    margin: 0;
    white-space: nowrap;
  }

  .editor-title > span:last-child {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .header-task-id {
    flex: 0 0 auto;
    color: var(--muted);
    font-size: .52em;
    font-weight: 750;
    font-variant-numeric: tabular-nums;
  }

  .editor-header-actions {
    --task-action-height: 2.1rem;
    --task-action-padding: .65rem;
    display: flex;
    flex: 0 0 auto;
    align-items: center;
    gap: .4rem;
  }

  .header-icon svg { width: 1rem; height: 1rem; fill: none; stroke: currentColor; stroke-linecap: round; stroke-linejoin: round; stroke-width: 1.8; }

  .header-icon {
    display: grid;
    width: 2.1rem;
    height: 2.1rem;
    place-items: center;
    border: 1px solid #cbc8be;
    border-radius: .5rem;
    background: #fff;
    color: var(--muted);
    padding: 0;
  }

  .header-icon:hover:not(:disabled) { background: #f7f5ef; color: var(--ink); }
  .delete-icon { color: var(--danger); }
  .delete-icon:hover:not(:disabled) { border-color: #d8aaa5; background: #fff2f0; color: var(--danger); }
  .close-icon { font-size: 1.35rem; line-height: 1; }

  @media (max-width: 600px) {
    .task-editor { padding: .75rem; }
    .editor-header { top: -.75rem; margin: -.75rem -.75rem .7rem; padding: .7rem .75rem; }

  }
</style>
