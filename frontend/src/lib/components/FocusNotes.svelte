<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { t, text, errorMessage } from '../i18n';
  import { ApiError } from '../api/client';
  import { editorKeys } from '../keyboard';
  import AppButton from './AppButton.svelte';

  export let taskId: number;
  export let value: string;
  export let saveState: 'idle' | 'saving' | 'saved' | 'error';
  export let saveError: unknown;
  export let editor: typeof import('./MarkdownEditor.svelte').default;

  const dispatch = createEventDispatcher<{ edit: string; flush: void; resolve: boolean }>();
</script>

<section use:editorKeys={() => dispatch('flush')} class="focus-description-editor" aria-label={$t('ui.focus.taskWorkingNotes')}>
  <div class="description-heading">
    <strong>{$t('ui.focus.workingNotes')}</strong>
    {#if saveState !== 'idle'}
      <span class:error-state={saveState === 'error'} class="save-state" aria-live="polite">
        {saveState === 'saving' ? $t('ui.geminiSettings.saving') : saveState === 'saved' ? $t('ui.focus.saved') : $t('ui.focus.saveFailed')}
      </span>
    {/if}
  </div>
  {#if saveState === 'error'}
    {#if saveError instanceof ApiError && saveError.status === 409}
      <p class="error" role="alert">{$t('api.descriptionChanged')}</p>
      <AppButton on:click={() => dispatch('resolve', false)}>{$t('ui.focus.reloadNotes')}</AppButton>
      <AppButton on:click={() => dispatch('resolve', true)}>{$t('ui.focus.saveMyNotes')}</AppButton>
    {:else}
      <p class="error" role="alert">{$text(errorMessage(saveError, 'ui.focus.couldNotSaveDescription'))}</p>
      <AppButton on:click={() => dispatch('flush')}>{$t('ui.focus.retrySave')}</AppButton>
    {/if}
  {/if}
  <svelte:component this={editor}
    bind:value
    documentId={taskId}
    label=""
    placeholder={$t('ui.focus.takeNotesUpdateChecklistsPasteLinksOrWrite')}
    on:input={(event) => dispatch('edit', event.detail)}
  />
</section>

<style>
  .focus-description-editor {
    margin-top: .7rem;
    border: 1px solid rgba(100, 95, 80, .15);
    border-radius: .8rem;
    background: rgba(255, 255, 255, .68);
    padding: .75rem;
  }
  .description-heading {
    display: flex;
    min-height: 1.5rem;
    align-items: center;
    justify-content: space-between;
    gap: .75rem;
    margin-bottom: .4rem;
    color: var(--muted);
    font-size: .76rem;
  }
  .description-heading strong { color: var(--ink); font-size: .8rem; }
  .save-state { color: var(--forest-2); font-size: .72rem; font-weight: 750; }
  .save-state.error-state { color: var(--danger); }
</style>
