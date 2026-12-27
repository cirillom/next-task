<script lang="ts">
  import { createEventDispatcher, onDestroy } from 'svelte';
  import { t, text, errorMessage, type Message } from '../i18n';
  import { api } from '../api/client';
  import { undoable } from '../undo';

  const dispatch = createEventDispatcher<{ undone: void }>();
  const labels = {
    finish: 'ui.undoToast.finished',
    abandon: 'ui.undoToast.abandoned',
    delete: 'ui.undoToast.deleted'
  };
  let timer: number | undefined;
  let busy = false;
  let error: Message = '';

  function wait() {
    window.clearTimeout(timer);
    timer = window.setTimeout(close, 10_000);
  }

  // Keep the message while someone is reading it or moving to the button.
  function pause() {
    window.clearTimeout(timer);
  }

  function close() {
    window.clearTimeout(timer);
    undoable.set(null);
  }

  const unsubscribe = undoable.subscribe((action) => {
    error = '';
    if (action) wait();
  });

  async function undo() {
    const action = $undoable;
    if (!action || busy) return;
    busy = true;
    pause();
    try {
      await api.undoTask(action.id, action.action);
      if ($undoable === action) close();
      dispatch('undone');
    } catch (reason) {
      if ($undoable === action) {
        error = errorMessage(reason, 'ui.undoToast.couldNotUndo');
        wait();
      }
    } finally {
      busy = false;
    }
  }

  onDestroy(() => {
    unsubscribe();
    close();
  });
</script>

<div class="undo-region" role="status">
  {#if $undoable}
    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <div class="undo-toast" on:mouseenter={pause} on:mouseleave={wait} on:focusin={pause} on:focusout={wait}>
      <span>{error ? $text(error) : $t(labels[$undoable.action], { title: $undoable.title })}</span>
      {#if !error}<button type="button" class="undo-button" disabled={busy} on:click={undo}>{$t('ui.undoToast.undo')}</button>{/if}
      <button type="button" class="undo-close" aria-label={$t('ui.blockTaskModal.close')} on:click={close}>×</button>
    </div>
  {/if}
</div>

<style>
  .undo-region { position: fixed; z-index: 90; bottom: 1.25rem; left: 50%; width: max-content; max-width: calc(100% - 2rem); transform: translateX(-50%); }
  .undo-toast { display: flex; align-items: center; gap: .6rem; border-radius: .7rem; background: #11271e; color: #fff; padding: .6rem .7rem .6rem 1rem; box-shadow: 0 12px 35px rgba(13, 30, 23, .35); font-size: .88rem; }
  .undo-toast span { overflow: hidden; max-width: 28rem; text-overflow: ellipsis; white-space: nowrap; }
  .undo-toast button { flex: 0 0 auto; border: 0; border-radius: .45rem; background: transparent; color: #f0bc58; padding: .35rem .6rem; font-weight: 750; }
  .undo-toast button:hover { background: #254637; }
  .undo-toast .undo-close { color: #cdd8d2; }

  @media (max-width: 760px) {
    .undo-region { bottom: 5rem; }
  }
</style>
