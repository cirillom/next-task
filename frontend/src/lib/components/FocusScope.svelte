<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { t } from '../i18n';
  import { dismissible } from '../keyboard';
  import type { NextScope, Tag } from '../api/types';
  import AppButton from './AppButton.svelte';
  import TagBadge from './TagBadge.svelte';
  import TagScopeFilters from './TagScopeFilters.svelte';

  export let tags: Tag[];
  export let scope: NextScope;
  export let draft: NextScope;
  export let editing = false;
  export let disabled = false;
  export let saving = false;
  export let conflict = false;

  const dispatch = createEventDispatcher<{ edit: void; close: void; save: void }>();
  $: tagById = new Map(tags.map((tag) => [tag.id, tag]));
</script>

<section class="session-scope" aria-label={$t('ui.focus.sessionScope')}>
  <div class="session-scope-heading">
    <strong>{$t('ui.focus.sessionScope')}</strong>
    <button type="button" disabled={disabled || saving} on:click={() => dispatch('edit')}>{$t('ui.focus.editScope')}</button>
  </div>
  {#each [
    { label: $t('ui.focus.include'), empty: $t('ui.focus.allTags'), ids: scope.include_tag_ids },
    { label: $t('ui.focus.exclude'), empty: $t('ui.focus.noneExcluded'), ids: scope.exclude_tag_ids }
  ] as group}
    <div class="scope-selection">
      <span>{group.label}</span>
      {#each group.ids as tagId (tagId)}
        {@const tag = tagById.get(tagId)}
        {#if tag}<TagBadge {tag}>{tag.display_name}</TagBadge>{:else}<small class="missing-tag">{$t('ui.focus.deletedTag', { value1: tagId })}</small>{/if}
      {:else}<span class="scope-empty">{group.empty}</span>{/each}
    </div>
  {/each}
  <p class="scope-match">{$t('ui.focus.matchIncludedTags')} <strong>{scope.tag_match === 'all' ? $t('ui.tagScopeFilters.all') : $t('ui.tagScopeFilters.any')}</strong></p>

  {#if editing}
    <div use:dismissible={() => dispatch('close')} class="scope-editor">
      <TagScopeFilters {tags} scope={draft} matchName="session-tag-match" disabled={saving || conflict} on:change={(event) => (draft = event.detail)} />
      {#if conflict}<p class="error" role="alert">{$t('ui.focus.thisScopeChangedOnAnotherDeviceCloseAnd')}</p>{/if}
      <div class="scope-editor-actions">
        <AppButton disabled={saving} on:click={() => dispatch('close')}>{$t('ui.blockTaskModal.cancel')}</AppButton>
        <AppButton variant="primary" disabled={saving || conflict} on:click={() => dispatch('save')}>{saving ? $t('ui.geminiSettings.saving') : $t('ui.focus.saveScope')}</AppButton>
      </div>
    </div>
  {/if}
</section>

<style>
  .session-scope {
    display: grid;
    width: min(100%, 38rem);
    gap: .6rem;
    margin: 0 auto 2rem;
    border: 1px solid rgba(100, 95, 80, .14);
    border-radius: .8rem;
    background: rgba(255, 255, 255, .7);
    padding: .8rem;
    text-align: left;
  }
  .session-scope-heading { display: flex; align-items: center; justify-content: space-between; gap: .75rem; }
  .session-scope-heading strong { color: var(--forest-2); font-size: .82rem; }
  .session-scope-heading button { border: 0; background: transparent; color: var(--forest-2); padding: .2rem; font-size: .78rem; font-weight: 750; text-decoration: underline; }
  .session-scope-heading button:disabled { opacity: .5; cursor: wait; }
  .scope-selection { display: flex; flex-wrap: wrap; align-items: center; gap: .35rem; }
  .scope-selection > span:first-child { min-width: 3.8rem; color: var(--muted); font-size: .72rem; font-weight: 750; }
  .scope-empty, .missing-tag { color: var(--muted); font-size: .76rem; }
  .scope-match { margin: 0; color: var(--muted); font-size: .74rem; }
  .scope-match strong { color: var(--ink); }
  .scope-editor { display: grid; gap: .8rem; border-top: 1px solid var(--line); padding-top: .75rem; }
  .scope-editor-actions { display: flex; justify-content: flex-end; gap: .5rem; }
</style>
