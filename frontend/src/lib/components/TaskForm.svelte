<script lang="ts">
  import { t, text, localized, errorMessage, type Message } from '../i18n';
  import { createEventDispatcher, onMount } from 'svelte';
  import { submitEditor } from '../keyboard';
  import { ApiError, api } from '../api/client';
  import type { Tag, Task, TaskInput, TaskSummary } from '../api/types';
  import { formatDateTime } from '../format';
  import DateTimeInput from './DateTimeInput.svelte';
  import TagPicker from './TagPicker.svelte';
  import TagBadge from './TagBadge.svelte';
  import AppButton from './AppButton.svelte';
  import TextField from './TextField.svelte';
  import NumberField from './NumberField.svelte';
  import TaskSearchSelect from './TaskSearchSelect.svelte';
  import BlockSummary from './BlockSummary.svelte';

  export let taskId = 0;
  export let initialTitle = '';
  export let initialDescription: string | null = '';
  export let initialPriority = 1;
  export let initialDueDate = '';
  export let initialLastWorked = '';
  export let initialParentTaskId = 0;
  export let initialTagIds: number[] = [];
  export let initialNewTags = '';
  export let taskDetails: Task | null = null;
  export let busy = false;
  export let error: Message = '';
  export let submitLabel = 'ui.taskForm.saveTask';
  export let busyLabel = 'ui.geminiSettings.saving';
  export let draftSubmitLabel = '';
  export let draftBusyLabel = 'ui.geminiSettings.saving';
  export let cancelLabel = 'ui.blockTaskModal.cancel';

  const dispatch = createEventDispatcher<{
    submit: TaskInput;
    draft: TaskInput;
    cancel: void;
    openTask: number;
    toggleSubtask: TaskSummary;
    createRelated: { kind: 'parent' | 'child' | 'blocks'; title: string };
    attachChild: TaskSummary;
    detachChild: TaskSummary;
    blockTarget: TaskSummary;
  }>();

  let tags: Tag[] = [];
  let MarkdownEditor: typeof import('./MarkdownEditor.svelte').default;
  let parentTasks: Task[] = [];

  let title = initialTitle;
  const originalDescription = initialDescription;
  let description = initialDescription || '';
  let priority = initialPriority;
  let dueDate = initialDueDate;
  let lastWorked = initialLastWorked;
  let parentTaskId = initialParentTaskId;
  let tagIds = [...initialTagIds];
  let suggestedNewTags = normalizedTagNames(initialNewTags);
  let loading = true;
  let creatingTag = false;
  let createdParentId = 0;
  let localError: Message = '';
  let formElement: HTMLFormElement;
  let tagPicker: TagPicker;
  const initialState = signature();
  function signature() { return JSON.stringify({...taskInput(), tag_ids: [...tagIds].sort((a,b) => a-b)}); }
  export function isDirty() { return !!tagPicker?.hasPendingCreation() || signature() !== initialState || Array.from(formElement?.querySelectorAll<HTMLInputElement>('input:invalid') || []).some(input => !!input.value); }
  export function requestSubmit() { if (!busy && !creatingTag) submitEditor(formElement); }
  export function hasContent() { return !!title.trim() || !!description || !!tagIds.length || !!dueDate || !!lastWorked || !!parentTaskId || !!tagPicker?.hasPendingCreation(); }
  export async function dismissalInput(): Promise<TaskInput | null> {
    if (loading || busy || creatingTag || !formElement?.reportValidity()) return null;
    if (!await tagPicker.savePendingCreation()) return null;
    return taskInput();
  }

  $: completedSubtasks = taskDetails?.subtasks.filter((subtask) => !!subtask.finished_at).length || 0;
  $: selectedParent = parentTasks.find((item) => item.id === parentTaskId)
    || (taskDetails?.parent_task?.id === parentTaskId ? taskDetails.parent_task : null);

  export function selectCreatedParent(created: Task) {
    parentTasks = [...parentTasks, created];
    parentTaskId = created.id;
  }

  export async function refreshRelatedTasks() {
    parentTasks = await api.tasks({ finished: false });
  }

  onMount(async () => {
    try {
      const [loadedTags, loadedTasks, editor] = await Promise.all([
        api.tags(),
        api.tasks({ finished: false }),
        import('./MarkdownEditor.svelte')
      ]);
      tags = loadedTags;
      parentTasks = loadedTasks;
      MarkdownEditor = editor.default;

    } catch (reason) {
      localError = errorMessage(reason, 'ui.taskForm.couldNotLoadTaskOptions');
    } finally {
      loading = false;
    }
  });

  function normalizeTagName(value: string): string {
    return value.trim();
  }

  function normalizedTagNames(value: string): string[] {
    const values = value
      .split(/[\n,]+/)
      .map(normalizeTagName)
      .filter(Boolean);
    return [...new Set(values)];
  }

  async function createAndSelectTag(input: {
    name: string;
    parent_tag_id: number | null;
    color: string;
    asParent?: boolean;
  }) {
    const name = input.name.trim();
    if (!name || creatingTag) return false;
    creatingTag = true;
    localError = '';
    try {
      let created: Tag;
      try {
        created = await api.createTag({
          name,
          color: input.color,
          parent_tag_id: input.parent_tag_id
        });
      } catch (reason) {
        if (!(reason instanceof ApiError) || reason.status !== 409) throw reason;
        tags = await api.tags();
        const concurrent = tags.find((tag) =>
          tag.name.toLowerCase() === name.toLowerCase() &&
          (input.parent_tag_id
            ? tag.parents.some((parent) => parent.id === input.parent_tag_id)
            : !tag.parents.length)
        );
        if (!concurrent) throw reason;
        created = concurrent;
      }

      tags = await api.tags();
      if (input.asParent) createdParentId = created.id;
      else if (!tagIds.includes(created.id)) tagIds = [...tagIds, created.id];
      suggestedNewTags = suggestedNewTags.filter((suggestion) => suggestion.toLowerCase() !== name.toLowerCase());
      return true;
    } catch (reason) {
      localError = errorMessage(reason, 'ui.taskForm.couldNotCreateTag');
      return false;
    } finally {
      creatingTag = false;
    }
  }

  function taskInput(): TaskInput {
    return {
      title,
      description: taskId && description === (originalDescription || '') ? originalDescription : description || null,
      priority,
      due_date: dueDate || null,
      last_worked_at: lastWorked ? new Date(lastWorked).toISOString() : null,
      parent_task_id: parentTaskId || null,
      tag_ids: tagIds
    };
  }

  async function submit() {
    localError = '';
    const input = await dismissalInput();
    if (input) dispatch('submit', input);
  }

  async function saveDraft() {
    localError = '';
    const input = await dismissalInput();
    if (input) dispatch('draft', input);
  }
</script>

{#if loading}
  <p class="empty">{$t('ui.taskForm.loadingTaskEditor')}</p>
{:else}
  <form bind:this={formElement} class="shared-task-form" on:submit|preventDefault={submit}>
    {#if taskDetails?.active_blocks.length}
      <BlockSummary blocks={taskDetails.active_blocks} on:openTask={(event) => dispatch('openTask', event.detail)} />
    {/if}
    <div class="title-row">
      <label>{$t('ui.taskForm.title')}<TextField bind:value={title} maxlength="500" autofocus required /></label>
    </div>

    <div class="metadata-row">
      <label>{$t('ui.taskCard.priority')}<NumberField bind:value={priority} min="1" /></label>
      <label>{$t('ui.taskCard.dueDate')}<DateTimeInput bind:value={dueDate} /></label>
      <label>{$t('ui.taskForm.lastWorked')}<DateTimeInput includeTime bind:value={lastWorked} /></label>
    </div>

    <section class="tags-section">
      <span class="field-label">{$t('ui.taskForm.directTags')}</span>
      <TagPicker
        bind:this={tagPicker}
        {tags}
        selectedIds={tagIds}
        suggestedNames={suggestedNewTags}
        creating={creatingTag}
        bind:createdParentId
        on:change={(event) => (tagIds = event.detail)}
        createTag={createAndSelectTag}
      />
      {#if taskDetails?.inherited_tags.length}
        <details class="inherited-tags" open>
          <summary>{$t('ui.taskForm.inherited', { count: taskDetails.inherited_tags.length })}</summary>
          <div class="inherited-tag-list">
            {#each taskDetails.inherited_tags as tag}
              <TagBadge {tag} inherited />
            {/each}
          </div>
        </details>
      {/if}
    </section>

    <svelte:component this={MarkdownEditor} bind:value={description} documentId={taskId} compact />


    <section class="hierarchy-panel" aria-label={$t('ui.taskForm.relations')}>
      <span class="field-label">{$t('ui.taskForm.relations')}</span>

      <div class="relation-group">
        <strong>{$t('ui.taskForm.parent')}</strong>
        {#if parentTaskId}
          <div class="relation-row">
            <button type="button" class="relation-link" on:click={() => dispatch('openTask', parentTaskId)}>{selectedParent?.title || $t('ui.taskForm.parentTask')} #{parentTaskId}</button>
            <AppButton disabled={busy} on:click={() => (parentTaskId = 0)}>{$t('ui.taskForm.removeParent')}</AppButton>
          </div>
        {:else}
          <TaskSearchSelect
            tasks={parentTasks}
            excludeIds={[taskId, ...(taskDetails?.subtasks.map((child) => child.id) || [])]}
            placeholder={$t('ui.taskForm.searchTaskToAddAsParent')}
            disabled={busy}
            on:select={(event) => (parentTaskId = event.detail.id)}
            on:create={(event) => dispatch('createRelated', { kind: 'parent', title: event.detail })}
          />
        {/if}
      </div>

      <div class="relation-group">
        <strong>{$t('ui.taskForm.children')} {#if taskDetails?.subtasks.length}<small>{$t('ui.taskForm.complete', { value1: completedSubtasks, value2: taskDetails.subtasks.length })}</small>{/if}</strong>
        {#each taskDetails?.subtasks || [] as subtask (subtask.id)}
          <div class:finished={!!subtask.finished_at} class:abandoned={!!subtask.abandoned_by_task_id} class="subtask-row">
            <button type="button" class="subtask-toggle" class:finished={!!subtask.finished_at} disabled={busy || creatingTag || !!subtask.abandoned_by_task_id} aria-label={subtask.finished_at ? $t('ui.taskForm.reopen', { value1: subtask.title }) : $t('ui.taskForm.finish', { value1: subtask.title })} on:click={() => dispatch('toggleSubtask', subtask)}>{subtask.finished_at ? '✓' : subtask.abandoned_by_task_id ? '–' : '○'}</button>
            <button type="button" class="subtask-open" on:click={() => dispatch('openTask', subtask.id)}>{subtask.title}{#if subtask.abandoned_by_task_id}{' '}<span class="abandoned-badge">{$t('ui.taskAbandonment.abandoned')}</span>{/if}</button>
            <small>#{subtask.id}</small>
            <AppButton className="relation-remove" disabled={busy} on:click={() => dispatch('detachChild', subtask)}>{$t('ui.blockTaskModal.remove')}</AppButton>
          </div>
        {/each}
        {#if taskId}
          <TaskSearchSelect
            tasks={parentTasks}
            excludeIds={[taskId, ...(taskDetails?.subtasks.map((child) => child.id) || [])]}
            placeholder={$t('ui.taskForm.searchTaskToAddAsChild')}
            disabled={busy}
            on:select={(event) => dispatch('attachChild', event.detail)}
            on:create={(event) => dispatch('createRelated', { kind: 'child', title: event.detail })}
          />
        {/if}
      </div>

      <div class="relation-group">
        <strong>{$t('ui.taskForm.blocks')}</strong>
        {#each taskDetails?.blocks_tasks || [] as blocked (blocked.id)}
          <div class="block-row"><span aria-hidden="true">→</span><button type="button" class="relation-link" on:click={() => dispatch('openTask', blocked.id)}>{blocked.title} #{blocked.id}</button></div>
        {/each}
        {#if taskId}
          <TaskSearchSelect
            tasks={parentTasks}
            excludeIds={[taskId, ...(taskDetails?.blocks_tasks.map((blocked) => blocked.id) || [])]}
            placeholder={$t('ui.taskForm.searchTaskToBlock')}
            disabled={busy}
            on:select={(event) => dispatch('blockTarget', event.detail)}
            on:create={(event) => dispatch('createRelated', { kind: 'blocks', title: event.detail })}
          />
        {/if}
      </div>
      {#if !taskId}<small class="relation-hint">{$t('ui.taskForm.saveThisTaskToAddChildrenOrTask')}</small>{/if}
    </section>

    {#if taskDetails}
      <section class="detail-panel compact-details">
        <dl>
          <div><dt>{$t('ui.taskForm.created')}</dt><dd>{$localized(formatDateTime(taskDetails.created_at))}</dd></div>
          {#if taskDetails.finished_at}<div><dt>{$t('ui.taskForm.finished')}</dt><dd>{$localized(formatDateTime(taskDetails.finished_at))}</dd></div>{/if}
        </dl>
      </section>
    {/if}

    {#if localError || error}<p class="error" role="alert">{$text(localError || error)}</p>{/if}
    <footer class="editor-actions">
      <span></span>
      <AppButton disabled={busy || creatingTag} on:click={() => dispatch('cancel')}>{$text(cancelLabel)}</AppButton>
      {#if draftSubmitLabel}
        <AppButton disabled={busy || creatingTag || !title.trim()} on:click={saveDraft}>{busy || creatingTag ? $text(draftBusyLabel) : $text(draftSubmitLabel)}</AppButton>
      {/if}
      <AppButton type="submit" variant="primary" disabled={busy || creatingTag || !title.trim()}>{busy || creatingTag ? $text(busyLabel) : $text(submitLabel)}</AppButton>
    </footer>
  </form>
{/if}

<style>
  .shared-task-form { display: grid; gap: .65rem; }

  .shared-task-form :global(input),
  .shared-task-form :global(select),
  .shared-task-form :global(textarea) { padding: .5rem .6rem; }

  .title-row label { width: 100%; }

  .metadata-row {
    display: grid;
    grid-template-columns: 1.2fr .65fr 1fr 1.25fr;
    gap: .55rem;
  }

  .hierarchy-panel {
    display: grid;
    gap: .55rem;
    border: 1px solid var(--line);
    border-radius: .65rem;
    background: #faf9f4;
    padding: .65rem .75rem;
  }

  .subtask-row {
    display: flex;
    align-items: center;
  }

  .relation-group { display: grid; gap: .35rem; border-top: 1px solid #e6e1d7; padding-top: .5rem; }
  .relation-group:first-of-type { border-top: 0; padding-top: 0; }
  .relation-group > strong { display: flex; gap: .4rem; align-items: baseline; font-size: .82rem; }
  .relation-group small, .relation-hint { color: var(--muted); font-size: .72rem; }
  .relation-row, .block-row { display: flex; align-items: center; gap: .5rem; }
  .relation-link { border: 0; background: transparent; color: var(--forest-2); padding: .2rem 0; text-align: left; font: inherit; font-weight: 700; }
  .relation-link:hover { text-decoration: underline; }

  .subtask-row {
    display: grid;
    grid-template-columns: 1.55rem minmax(0, 1fr) auto auto;
    gap: .35rem;
    border-radius: .4rem;
    padding: .18rem .3rem;
  }

  .subtask-row:hover { background: #f0eee7; }
  .subtask-row.finished, .subtask-row.abandoned { color: var(--muted); }
  .subtask-row small { color: var(--muted); font-size: .7rem; }
  .subtask-row :global(.relation-remove) { min-height: 1.55rem; padding: .2rem .45rem; font-size: .7rem; }

  .subtask-toggle {
    display: grid;
    width: 1.45rem;
    height: 1.45rem;
    place-items: center;
    border: 1px solid #9bb0a3;
    border-radius: 50%;
    background: #fff;
    color: var(--forest-2);
    padding: 0;
    font-size: .8rem;
    font-weight: 900;
  }

  .subtask-toggle.finished { border-color: var(--forest); background: var(--forest); color: #fff; }

  .subtask-open {
    min-width: 0;
    overflow: hidden;
    border: 0;
    background: transparent;
    color: inherit;
    padding: .2rem 0;
    font: inherit;
    text-align: left;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .subtask-open:hover { text-decoration: underline; text-underline-offset: .14rem; }

  .tags-section { display: grid; gap: .3rem; }

  .inherited-tags { color: var(--muted); font-size: .72rem; }
  .inherited-tags summary { width: fit-content; cursor: pointer; color: var(--forest-2); font-weight: 700; }
  .inherited-tag-list { display: flex; flex-wrap: wrap; gap: .3rem; margin-top: .35rem; }
  .compact-details { margin-top: 0; padding-top: .5rem; }
  .compact-details dl { display: flex; flex-wrap: wrap; gap: .4rem 1.1rem; }
  .compact-details dl > div { display: flex; grid-template-columns: none; gap: .35rem; padding: 0; font-size: .75rem; }


  .editor-actions {
    bottom: -1rem;
    grid-template-columns: 1fr repeat(3, auto);
    margin: .65rem -1rem -1rem;
    padding: .7rem 1rem;
  }

  @media (max-width: 800px) {
    .metadata-row { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  }

  @media (max-width: 600px) {
    .metadata-row { grid-template-columns: 1fr; }
    .editor-actions { bottom: -.75rem; margin: .6rem -.75rem -.75rem; padding: .65rem .75rem; }
  }
</style>
