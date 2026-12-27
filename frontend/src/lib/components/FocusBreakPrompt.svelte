<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { t, localized } from '../i18n';
  import { dialog } from '../keyboard';
  import AppButton from './AppButton.svelte';

  export let resolution: 'finished' | 'blocked';
  export let breakLabel: string;

  const dispatch = createEventDispatcher<{ keep: void; start: void }>();
</script>

<div class="break-prompt-backdrop" role="presentation">
  <section use:dialog={{close: () => dispatch('keep')}} class="break-prompt" role="dialog" aria-modal="true" aria-labelledby="break-prompt-title" aria-describedby="break-prompt-description">
    <p class="eyebrow">{resolution === 'finished' ? $t('ui.focus.taskCompleted') : $t('ui.focus.taskBlocked')}</p>
    <h2 id="break-prompt-title">{$t('ui.focus.startABreak')}</h2>
    <p id="break-prompt-description">{$t('ui.focus.takeABreakNowOrKeepTheCurrent')}</p>
    <div class="break-prompt-actions">
      <AppButton on:click={() => dispatch('keep')}>{$t('ui.focus.keepFocusing')}</AppButton>
      <AppButton variant="primary" on:click={() => dispatch('start')}>{$localized(breakLabel)}</AppButton>
    </div>
  </section>
</div>

<style>
  .break-prompt-backdrop {
    position: fixed;
    z-index: 50;
    inset: 0;
    display: grid;
    place-items: center;
    background: rgba(22, 28, 24, .28);
    padding: 1rem;
  }
  .break-prompt {
    width: min(100%, 28rem);
    border: 1px solid rgba(100, 95, 80, .16);
    border-radius: .9rem;
    background: var(--paper);
    box-shadow: 0 24px 70px rgba(30, 35, 31, .22);
    padding: 1.35rem;
    text-align: left;
  }
  .break-prompt .eyebrow,
  .break-prompt h2,
  .break-prompt p { margin: 0; }
  .break-prompt h2 { margin-top: .2rem; font-size: 1.45rem; }
  .break-prompt p:not(.eyebrow) { margin-top: .5rem; color: var(--muted); line-height: 1.45; }
  .break-prompt-actions { display: flex; justify-content: flex-end; gap: .65rem; margin-top: 1.15rem; }

  @media (max-width: 640px) {
    .break-prompt-actions { flex-wrap: wrap; }
  }
</style>
