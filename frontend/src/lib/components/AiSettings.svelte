<script lang="ts">
  import { t, text, message, errorMessage, type Message } from '../i18n';
  import { onMount } from 'svelte';
  import { aiApi, type AiModel, type AiSettings } from '../api/ai';
  import AppButton from './AppButton.svelte';
  import TextField from './TextField.svelte';

  const keyPages: Partial<Record<AiSettings['provider'], string>> = {
    gemini: 'https://aistudio.google.com/app/apikey',
    openai: 'https://platform.openai.com/api-keys',
    anthropic: 'https://platform.claude.com/settings/keys'
  };

  let providers: AiSettings[] = [];
  let selected: AiSettings['provider'] = 'gemini';
  let apiKey = '';
  let server = '';
  let models: AiModel[] = [];
  let selectedModel = '';
  let modelsLoading = false;
  let modelError: Message = '';
  let loading = true;
  let busy = false;
  let error: Message = '';
  let notice: Message = '';
  let modelRequest = 0;

  $: current = providers.find((item) => item.provider === selected);

  async function load() {
    providers = await aiApi.settings();
  }

  onMount(async () => {
    try {
      await load();
      selected = providers.find((item) => item.active)?.provider ?? selected;
      await showProvider();
    } catch (reason) {
      error = errorMessage(reason, 'ui.aiSettings.couldNotLoadSettings');
    } finally {
      loading = false;
    }
  });

  async function showProvider() {
    apiKey = '';
    error = '';
    notice = '';
    await loadModels();
  }

  async function loadModels() {
    const request = ++modelRequest;
    const settings = providers.find((item) => item.provider === selected);
    models = [];
    modelError = '';
    modelsLoading = false;
    selectedModel = settings?.model || '';
    server = settings?.server || '';
    if (!settings?.configured) return;
    modelsLoading = true;
    try {
      const loaded = await aiApi.models(settings.provider);
      if (request === modelRequest) models = loaded;
    } catch (reason) {
      if (request === modelRequest) modelError = errorMessage(reason, 'ui.aiSettings.couldNotLoadModels');
    } finally {
      if (request === modelRequest) modelsLoading = false;
    }
  }

  async function run(action: () => Promise<AiSettings>, done: string, failed: string, reloadModels = true) {
    busy = true;
    error = '';
    notice = '';
    try {
      const updated = await action();
      apiKey = '';
      await load();
      notice = message(done, { provider: updated.name });
      if (reloadModels) void loadModels();
    } catch (reason) {
      error = errorMessage(reason, failed);
    } finally {
      busy = false;
    }
  }

  const save = () => run(() => aiApi.save(selected, { api_key: apiKey, ...(selected === 'ollama' ? { server } : {}) }), 'ui.aiSettings.saved', 'ui.aiSettings.couldNotSave');
  const activate = () => run(() => aiApi.activate(selected), 'ui.aiSettings.activated', 'ui.aiSettings.couldNotSave', false);
  const saveModel = () => run(() => aiApi.saveModel(selected, selectedModel), 'ui.aiSettings.modelSaved', 'ui.aiSettings.couldNotSaveModel', false);

  function remove() {
    if (!current || !window.confirm($t('ui.aiSettings.confirmRemove', { provider: current.name }))) return;
    void run(() => aiApi.remove(selected), 'ui.aiSettings.removed', 'ui.aiSettings.couldNotRemove');
  }
</script>

<section class="panel">
  <div class="integration-heading">
    <div>
      <p class="eyebrow">{$t('ui.aiSettings.aiIntegration')}</p>
      <h2>{$t('ui.aiSettings.textToTask')}</h2>
    </div>
    {#if current?.configured}<span class="configured">{current.active ? $t('ui.aiSettings.inUse') : $t('ui.aiSettings.configured')}</span>{/if}
  </div>
  <p class="muted">{$t('ui.aiSettings.addKey')}</p>
  {#if loading}
    <p class="muted">{$t('ui.aiSettings.loadingIntegrationSettings')}</p>
  {:else}
    <form on:submit|preventDefault={save}>
      <label>
        {$t('ui.aiSettings.provider')}
        <select bind:value={selected} disabled={busy} on:change={() => void showProvider()}>
          {#each providers as item (item.provider)}<option value={item.provider}>{item.name}</option>{/each}
        </select>
      </label>
      {#if selected === 'ollama'}
        <label>
          {$t('ui.aiSettings.server')}
          <TextField type="url" bind:value={server} maxlength="500" placeholder={$t('ui.aiSettings.serverPlaceholder')} required />
        </label>
        <label>
          {$t('ui.aiSettings.serverKey')}
          <TextField type="password" bind:value={apiKey} maxlength="512" autocomplete="off" placeholder={current?.masked_key || ''} />
        </label>
        <p class="help">{$t('ui.aiSettings.serverHelp')}</p>
      {:else}
        <label>
          {$t('ui.aiSettings.apiKey')}
          <TextField
            type="password"
            bind:value={apiKey}
            minlength="20"
            maxlength="512"
            autocomplete="off"
            placeholder={current?.masked_key || $t('ui.aiSettings.pasteYourApiKey')}
            required
          />
        </label>
        <p class="help"><a href={keyPages[selected]} target="_blank" rel="noreferrer">{$t('ui.aiSettings.getKey')}</a></p>
      {/if}
      {#if error}<p class="error" role="alert">{$text(error)}</p>{/if}
      {#if notice}<p class="notice">{$text(notice)}</p>{/if}
      <div class="integration-actions">
        {#if current?.configured}
          <AppButton variant="danger" disabled={busy} on:click={remove}>{$t('ui.aiSettings.remove')}</AppButton>
        {/if}
        <span></span>
        {#if current?.configured && !current.active}
          <AppButton disabled={busy} on:click={activate}>{$t('ui.aiSettings.useProvider')}</AppButton>
        {/if}
        <AppButton type="submit" variant="primary" disabled={busy || (selected === 'ollama' ? !server.trim() : apiKey.trim().length < 20)}>
          {busy ? $t('ui.aiSettings.saving') : selected === 'ollama' ? $t('ui.aiSettings.saveServer') : current?.configured ? $t('ui.aiSettings.replaceKey') : $t('ui.aiSettings.saveKey')}
        </AppButton>
      </div>
    </form>
    {#if current?.configured}
      <div class="model-settings">
        <label for="ai-model">{$t('ui.aiSettings.modelForTextToTask')}</label>
        <div class="model-actions">
          <select id="ai-model" bind:value={selectedModel} disabled={busy || modelsLoading || models.length === 0}>
            {#if selectedModel && !models.some((model) => model.id === selectedModel)}
              <option value={selectedModel}>{$t('ui.aiSettings.currentDefault', { value1: selectedModel })}</option>
            {/if}
            {#each models as model}
              <option value={model.id}>{model.name === model.id ? model.id : `${model.name} (${model.id})`}</option>
            {/each}
          </select>
          <AppButton disabled={busy || modelsLoading} on:click={loadModels}>{$t('ui.aiSettings.refresh')}</AppButton>
          <AppButton variant="primary" disabled={busy || modelsLoading || !models.some((model) => model.id === selectedModel) || selectedModel === current.model} on:click={saveModel}>{$t('ui.aiSettings.saveModel')}</AppButton>
        </div>
        <p class="help">{modelsLoading ? $t('ui.aiSettings.loadingModels') : $t('ui.aiSettings.modelHelp', { model: current.model || '—' })}</p>
        {#if modelError}<p class="error" role="alert">{$text(modelError)}</p>{/if}
      </div>
    {/if}
  {/if}
</section>

<style>
  .integration-heading, .integration-actions { display: flex; align-items: center; gap: .8rem; }
  .integration-heading { justify-content: space-between; }
  .integration-heading h2 { margin-bottom: .35rem; }
  .configured { border-radius: 99rem; background: #e2f0e8; color: #21563d; padding: .3rem .6rem; font-size: .75rem; font-weight: 750; }
  .integration-actions span { flex: 1; }
  .model-settings { margin-top: 1.25rem; display: grid; gap: .6rem; }
  .model-actions { display: flex; gap: .5rem; flex-wrap: wrap; align-items: center; }
  .model-actions select { flex: 1 1 16rem; }
</style>
