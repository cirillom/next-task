<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { t } from '../i18n';
  import type { Task } from '../api/types';
  import TaskQueue from './TaskQueue.svelte';

  export let tasks: Task[];
  export let currentTaskId: number | null;
  export let loading = false;
  export let busyTaskId: number | null = null;
  export let blocked: '' | 'false' | 'true';

  let open = false;
  const dispatch = createEventDispatcher<{ filter: void }>();
</script>

<div class="choose-task-row">
  <button type="button" class="choose-task-toggle" aria-expanded={open} on:click={() => (open = !open)}>
    <span>{open ? $t('ui.focus.hideTaskQueue') : $t('ui.focus.chooseAnotherTask')}</span>
    <span class="queue-count">{tasks.length}</span>
    <span aria-hidden="true">{open ? '▴' : '▾'}</span>
  </button>
</div>

{#if open}
  <section class="session-tasks" aria-label={$t('ui.focus.tasksInThisPomodoroSessionScope')}>
    <div class="session-tasks__heading">
      <h2>{$t('ui.focus.queue')}</h2>
      <label class="blocked-filter">
        <span>{$t('ui.focus.blocked')}</span>
        <select bind:value={blocked} on:change={() => dispatch('filter')}>
          <option value="">{$t('ui.focus.either')}</option>
          <option value="false">{$t('ui.focus.notBlocked')}</option>
          <option value="true">{$t('ui.focus.blocked')}</option>
        </select>
      </label>
    </div>

    {#if loading}
      <p class="task-list-empty">{$t('ui.focus.loadingTasks')}</p>
    {:else if tasks.length === 0}
      <p class="task-list-empty">{$t('ui.focus.noMatchingUnfinishedTasks')}</p>
    {:else}
      <TaskQueue
        {tasks}
        {currentTaskId}
        allowFocus={true}
        allowUnblock={true}
        {busyTaskId}
        on:open
        on:focus
        on:unblock
      />
    {/if}
  </section>
{/if}

<style>
  .choose-task-row { display: flex; justify-content: center; margin-top: 1.5rem; }
  .choose-task-toggle {
    display: inline-flex;
    align-items: center;
    gap: .5rem;
    border: 1px solid rgba(80, 75, 65, .18);
    border-radius: 999px;
    background: rgba(255, 255, 255, .55);
    color: var(--forest-2);
    padding: .48rem .75rem;
    font-size: .8rem;
    font-weight: 750;
  }
  .choose-task-toggle:hover { background: #fff; }
  .queue-count { min-width: 1.35rem; border-radius: 999px; background: #e8ede9; padding: .08rem .35rem; text-align: center; font-size: .7rem; }
  .session-tasks { margin-top: .85rem; padding-top: 1rem; border-top: 1px solid rgba(100, 95, 80, .16); }
  .session-tasks__heading {
    display: flex;
    align-items: end;
    justify-content: space-between;
    gap: 1rem;
    margin-bottom: .75rem;
  }
  .session-tasks__heading h2 { margin: 0; font-size: 1.15rem; }
  .blocked-filter {
    display: grid;
    min-width: 9.5rem;
    gap: .2rem;
    margin: 0;
    color: var(--muted);
    font-size: .7rem;
    font-weight: 800;
  }
  .blocked-filter select { min-width: 0; }
  .task-list-empty { margin: .6rem 0 0; color: var(--muted); font-size: .82rem; }

  @media (max-width: 640px) {
    .session-tasks__heading { align-items: flex-start; flex-direction: column; }
    .blocked-filter { width: 100%; }
  }
</style>
