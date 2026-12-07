<script lang="ts">
  import { onMount } from 'svelte';
  import { t, text, errorMessage, type Message } from '../i18n';
  import { api } from '../api/client';
  import type { PersonalAccessToken } from '../api/types';
  import { formatDateTime } from '../format';
  import AppButton from './AppButton.svelte';
  import TextField from './TextField.svelte';
  import PasswordField from './PasswordField.svelte';

  const resources = [
    { id: 'profile', label: 'ui.accessTokens.profile' },
    { id: 'tasks', label: 'ui.accessTokens.tasks' },
    { id: 'tags', label: 'ui.accessTokens.tags' },
    { id: 'pomodoro', label: 'ui.accessTokens.pomodoro' },
    { id: 'notifications', label: 'ui.accessTokens.notifications' },
    { id: 'settings', label: 'ui.accessTokens.settings' },
    { id: 'gemini', label: 'ui.accessTokens.gemini' }
  ];
  let tokens: PersonalAccessToken[] = [];
  let name = '';
  let password = '';
  let permissions: string[] = [];
  let created: (PersonalAccessToken & { token: string }) | null = null;
  let loading = true;
  let busy = false;
  let error: Message = '';

  function toggle(permission: string, checked: boolean) {
    const read = permission.replace(':write', ':read');
    const write = permission.replace(':read', ':write');
    if (checked) permissions = [...new Set([...permissions, read, permission])];
    else permissions = permissions.filter(value => value !== permission && value !== write);
  }

  onMount(async () => {
    try { tokens = await api.accessTokens(); }
    catch (reason) { error = errorMessage(reason, 'ui.accessTokens.couldNotLoad'); }
    finally { loading = false; }
  });

  async function create() {
    busy = true;
    error = '';
    created = null;
    try {
      created = await api.createAccessToken(name, password, permissions);
      tokens = [created, ...tokens];
      name = password = '';
    } catch (reason) { error = errorMessage(reason, 'ui.accessTokens.couldNotCreate'); }
    finally { busy = false; }
  }

  async function revoke(id: number) {
    busy = true;
    error = '';
    try {
      await api.revokeAccessToken(id);
      tokens = tokens.filter(token => token.id !== id);
      if (created?.id === id) created = null;
    } catch (reason) { error = errorMessage(reason, 'ui.accessTokens.couldNotRevoke'); }
    finally { busy = false; }
  }
</script>

<section class="panel access-token-settings">
  <h2>{$t('ui.accessTokens.title')}</h2>
  <p class="help">{$t('ui.accessTokens.description')}</p>
  {#if loading}<p class="muted">{$t('ui.accessTokens.loading')}</p>{/if}
  <form on:submit|preventDefault={create}>
    <label>{$t('ui.accessTokens.name')}<TextField id="access-token-name" bind:value={name} maxlength={100} required disabled={busy} /></label>
    <fieldset disabled={busy}>
      <legend>{$t('ui.accessTokens.permissions')}</legend>
      <table class="token-permissions">
        <thead><tr><th scope="col">{$t('ui.accessTokens.resource')}</th><th scope="col">{$t('ui.accessTokens.read')}</th><th scope="col">{$t('ui.accessTokens.write')}</th></tr></thead>
        <tbody>
          {#each resources as resource}
            <tr>
              <th scope="row">{$t(resource.label)}</th>
              <td><input type="checkbox" value={`${resource.id}:read`} aria-label={`${$t(resource.label)}: ${$t('ui.accessTokens.read')}`} checked={permissions.includes(`${resource.id}:read`)} on:change={(event) => toggle(`${resource.id}:read`, event.currentTarget.checked)} /></td>
              <td>{#if resource.id !== 'profile'}<input type="checkbox" value={`${resource.id}:write`} aria-label={`${$t(resource.label)}: ${$t('ui.accessTokens.write')}`} checked={permissions.includes(`${resource.id}:write`)} on:change={(event) => toggle(`${resource.id}:write`, event.currentTarget.checked)} />{:else}—{/if}</td>
            </tr>
          {/each}
        </tbody>
      </table>
      <p class="help">{$t('ui.accessTokens.writeIncludesRead')}</p>
    </fieldset>
    <PasswordField id="access-token-password" label={$t('ui.accountSettings.currentPassword')} bind:value={password} autocomplete="current-password" required disabled={busy} />
    <AppButton type="submit" variant="primary" disabled={busy || loading || permissions.length === 0}>{$t('ui.accessTokens.create')}</AppButton>
  </form>
  {#if error}<p class="error" role="alert">{$text(error)}</p>{/if}
  {#if created}
    <div class="notice" role="status">
      <p>{$t('ui.accessTokens.copyNow')}</p>
      <label>{$t('ui.accessTokens.personalAccessToken')}<TextField id="created-access-token" value={created.token} readonly autocomplete="off" spellcheck={false} /></label>
    </div>
  {/if}
  {#each tokens as token (token.id)}
    <div class="token-row">
      <div><strong>{token.name}</strong><p class="help">{$t('ui.accessTokens.expires', { date: formatDateTime(token.expires_at) })}</p><small>{token.permissions.join(', ')}</small></div>
      <AppButton variant="danger" disabled={busy} on:click={() => revoke(token.id)}>{$t('ui.accessTokens.revoke')}</AppButton>
    </div>
  {/each}
  {#if !loading && tokens.length === 0}<p class="muted">{$t('ui.accessTokens.none')}</p>{/if}
</section>

<style>
  .token-permissions { width: 100%; border-collapse: collapse; font-size: .85rem; }
  .token-permissions th { text-align: left; }
  .token-permissions td { text-align: center; }
  .token-permissions th, .token-permissions td { padding: .4rem; }
  .token-permissions input { width: 1.25rem; height: 1.25rem; }
  .token-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: .75rem; align-items: center; margin-top: 1rem; border-top: 1px solid var(--line); padding-top: .75rem; }
  .token-row p { margin: .25rem 0; }
  .token-row small { color: var(--muted); overflow-wrap: anywhere; }
  .notice { margin-top: 1rem; }
</style>
