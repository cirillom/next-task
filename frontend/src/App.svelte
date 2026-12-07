<script lang="ts">
  import { t, text, errorMessage, type Message } from './lib/i18n';
  import { onMount, setContext, tick } from 'svelte';
  import { hasDialog, isSaveKey, isTyping, isModified, navigateFromDialogs, submitEditor } from './lib/keyboard';
  import KeyboardHelp from './lib/components/KeyboardHelp.svelte';
  import { ApiError, api } from './lib/api/client';
  import type { NextScope, User } from './lib/api/types';
  import AppButton from './lib/components/AppButton.svelte';
  import Login from './pages/Login.svelte';
  import Next from './pages/Next.svelte';
  import Focus from './pages/Focus.svelte';
  import Drafts from './pages/Drafts.svelte';
  import Settings from './pages/Settings.svelte';
  import Tags from './pages/Tags.svelte';
  import QuickCapture from './lib/components/QuickCapture.svelte';
  import TaskEditor from './pages/TaskEditor.svelte';
  import Tasks from './pages/Tasks.svelte';
  import VerifyEmail from './pages/VerifyEmail.svelte';
  import PasswordRecovery from './pages/PasswordRecovery.svelte';
  import AcceptInvitation from './pages/AcceptInvitation.svelte';
  import LanguageSelector from './lib/components/LanguageSelector.svelte';
  import NotificationsBell from './lib/components/NotificationsBell.svelte';
  import { setLanguage } from './lib/i18n';
  import { parseTaskHashTarget, unsubscribeCurrentDevice } from './lib/notifications';
  import { focusDescriptionSaves } from './lib/focusDescriptionSaves';
  import { cardDescriptionSaves } from './lib/cardDescriptionSaves';
  import { compact, widgetToken } from './lib/widgetAuth';
  import { clearReferenceResolver, referenceNavigation, type ReferenceKey } from './lib/referenceResolver';

  type View = 'next' | 'tasks' | 'drafts' | 'tags' | 'settings' | 'focus';
  const views: View[] = ['next', 'tasks', 'drafts', 'tags', 'settings', 'focus'];
  let nav: Array<{ id: Exclude<View, 'focus'>; label: string; icon: string }>;
  $: nav = [
    { id: 'next', label: $t('ui.app.next'), icon: '◆' },
    { id: 'tasks', label: $t('ui.app.tasks'), icon: '☷' },
    { id: 'drafts', label: $t('ui.app.drafts'), icon: '✎' },
    { id: 'tags', label: $t('ui.app.tags'), icon: '#' },
    { id: 'settings', label: $t('ui.app.settings'), icon: '⚙' }
  ];

  let shortcutHelpOpen = false;
  let sidebarHidden = false;
  async function keydown(event: KeyboardEvent) {
    if (!user || accountView || event.defaultPrevented || event.isComposing || hasDialog()) return;
    if (isSaveKey(event)) {
      const form = document.querySelector<HTMLFormElement>('form[data-shortcut-save]');
      if (form) {event.preventDefault(); if (!event.repeat) submitEditor(form);}
      return;
    }
    if (event.repeat || isModified(event) || isTyping(event.target)) return;
    if (event.key.toLowerCase() === 'n') {event.preventDefault(); openTask(0);}
    else if (event.key === '?') {event.preventDefault(); shortcutHelpOpen = true;}
    else if (event.key === '/') {
      if (view !== 'tasks' && view !== 'tags') return;
      event.preventDefault();
      await tick();
      const search = document.querySelector<HTMLInputElement>('.content input[type="search"]');
      search?.focus(); search?.select();
    }
  }

  let user: User | null = null;
  let tagsPage: Tags;
  let targetTagId = 0;
  let view: View = 'next';
  let loading = true;
  let error: Message = '';
  let editorTaskId: number | null = null;
  let editorBlockerTitle = '';
  let quickCaptureOpen = false;
  let draftCount = 0;
  let refreshKey = 0;
  let focusTaskVersion = 0;
  let focusScope: NextScope = { include_tag_ids: [], exclude_tag_ids: [], tag_match: 'all' };
  let accountView: 'verify-email' | 'forgot-password' | 'reset-password' | 'accept-invite' | null = null;
  let accountToken: string | null = null;
  let pendingNotificationTaskId: number | null = null;

  async function loadDraftCount() {
    try {
      draftCount = (await api.drafts()).length;
    } catch {
      draftCount = 0;
    }
  }

  async function openNotificationTask(taskId: number | null) {
    quickCaptureOpen = false;
    editorTaskId = null;
    if (taskId === null) {
      navigate('tasks');
      return;
    }
    try {
      await api.task(taskId);
      openTask(taskId);
    } catch {
      navigate('tasks');
    }
  }

  async function flushPendingNotificationTask() {
    if (pendingNotificationTaskId === null) return;
    const taskId = pendingNotificationTaskId;
    pendingNotificationTaskId = null;
    history.replaceState(null, '', '#/tasks');
    await openNotificationTask(taskId);
  }

  async function initialize() {
    try {
      user = await api.me();
      setLanguage(user.language, false);
      if (view === 'focus') {
        const activeSession = await api.pomodoroSession();
        if (activeSession) {
          focusScope = activeSession.scope;
        }
      }
      await loadDraftCount();
      await flushPendingNotificationTask();
    } catch (reason) {
      if (!(reason instanceof ApiError) || reason.status !== 401) error = errorMessage(reason, 'ui.app.couldNotStartNextTask');
      clearReferenceResolver();
      cardDescriptionSaves.clear();
      user = null;
    } finally { loading = false; }
  }

  async function readHash() {
    const [requested, query = ''] = location.hash.replace('#/', '').split('?', 2);
    accountView = requested === 'verify-email' || requested === 'forgot-password' || requested === 'reset-password' || requested === 'accept-invite' ? requested : null;
    accountToken = new URLSearchParams(query).get('token');
    if (accountView) return;
    const candidate = requested as View;
    const nextView = views.includes(candidate) ? candidate : 'next';
    const nextTagId = nextView === 'tags' ? Number(new URLSearchParams(query).get('tag')) || 0 : 0;
    const hashTaskId = parseTaskHashTarget(location.hash);
    const next = () => {view = nextView; targetTagId = nextTagId;};
    if (view === 'tags' && tagsPage && (nextView !== view || nextTagId !== targetTagId)) {
      if (!await tagsPage.requestReferenceNavigation(next)) {
        history.replaceState(null, '', `#/tags${targetTagId ? `?tag=${targetTagId}` : ''}`);
        return;
      }
    } else next();
    if (hashTaskId !== null) {
      if (user) {
        history.replaceState(null, '', '#/tasks');
        void openNotificationTask(hashTaskId);
      } else {
        pendingNotificationTaskId = hashTaskId;
      }
    }
  }
  function navigate(nextView: View) {
    const next = () => { location.hash = `/${nextView}`; view = nextView; };
    if (view === 'tags' && tagsPage) void tagsPage.requestReferenceNavigation(next);
    else next();
  }
  async function logout() {
    if (compact) {
      widgetToken.set(null);
    } else {
      let pushEndpoint: string | null = null;
      try {
        pushEndpoint = await unsubscribeCurrentDevice();
      } catch {
        // Logout must still succeed if browser push state is unavailable.
      }
      await api.logout(pushEndpoint);
    }
    focusDescriptionSaves.clear();
    cardDescriptionSaves.clear();
    clearReferenceResolver();
    user = null;
    draftCount = 0;
  }

  setContext(referenceNavigation, (target: ReferenceKey) => navigateFromDialogs(() => {
    const next = () => {
      editorTaskId = null;
      quickCaptureOpen = false;
      if (target.kind === 'task') openTask(target.id);
      else {targetTagId = target.id; location.hash = `#/tags?tag=${target.id}`; view = 'tags';}
    };
    if (view === 'tags' && tagsPage) tagsPage.requestReferenceNavigation(next);
    else next();
  }));

  function taskEditorChanged() {
    if (view === 'focus') focusTaskVersion += 1;
    else if (view !== 'tags') refreshKey += 1;
    void loadDraftCount();
  }

  function taskEditorSaved() {
    editorTaskId = null;
    taskEditorChanged();
  }

  function taskEditorDeleted() {
    editorTaskId = null;
    taskEditorChanged();
  }

  function openTask(taskId: number) {
    if (taskId === 0) {
      quickCaptureOpen = true;
      return;
    }
    editorTaskId = taskId;
    editorBlockerTitle = '';
  }

  function createBlocker(request: { taskId: number; title: string }) {
    editorBlockerTitle = request.title;
    editorTaskId = request.taskId;
  }

  function quickCaptureSaved() {
    quickCaptureOpen = false;
    taskEditorChanged();
  }

  async function startFocus(scope: NextScope) {
    try {
      const activeSession = await api.pomodoroSession();
      if (activeSession) {
        focusScope = activeSession.scope;
      } else {
        focusScope = scope;
      }
      focusTaskVersion = 0;
      navigate('focus');
    } catch (reason) {
      error = errorMessage(reason, 'ui.app.couldNotOpenThePomodoroSession');
    }
  }

  function endFocus() {
    editorTaskId = null;
    focusScope = { include_tag_ids: [], exclude_tag_ids: [], tag_match: 'all' };
    navigate('next');
  }

  onMount(() => {
    const unsubscribeToken = widgetToken.subscribe(token => {
      if (compact && !token) {
        user = null;
        focusDescriptionSaves.clear();
        cardDescriptionSaves.clear();
        clearReferenceResolver();
      }
    });
    const onSwMessage = (event: MessageEvent) => {
      if (event.data?.type !== 'notification-click' || typeof event.data.url !== 'string') return;
      const taskId = parseTaskHashTarget(event.data.url);
      if (taskId !== null) {
        if (user) {
          view = 'tasks';
          history.replaceState(null, '', '#/tasks');
          void openNotificationTask(taskId);
        } else {
          pendingNotificationTaskId = taskId;
          location.hash = `/tasks?task=${taskId}`;
        }
      } else if (event.data.url.includes('#/settings')) {
        navigate('settings');
      }
    };
    readHash();
    window.addEventListener('hashchange', readHash);
    document.addEventListener('keydown', keydown);
    if ('serviceWorker' in navigator) navigator.serviceWorker.addEventListener('message', onSwMessage);
    void initialize();
    return () => {
      unsubscribeToken();
      window.removeEventListener('hashchange', readHash);
      document.removeEventListener('keydown', keydown);
      if ('serviceWorker' in navigator) navigator.serviceWorker.removeEventListener('message', onSwMessage);
    };
  });
</script>

{#if !user && accountView !== 'accept-invite'}<div class="signed-out-language"><LanguageSelector /></div>{/if}
{#if user && compact}<div class="widget-account"><span>{user.display_name}</span><AppButton on:click={logout}>{$t('ui.app.signOut')}</AppButton></div>{/if}
{#if loading}
  <main class="splash"><div class="brand-mark">✓</div><h1>{$t('ui.app.nextTask')}</h1><p>{$t('ui.app.openingYourTasks')}</p></main>
{:else if accountView}
  {#key `${accountView}:${accountToken}`}
    {#if accountView === 'verify-email'}
      <VerifyEmail token={accountToken} signedIn={user !== null} />
    {:else if accountView === 'accept-invite'}
      <AcceptInvitation token={accountToken} signedIn={user !== null} />
    {:else}
      <PasswordRecovery reset={accountView === 'reset-password'} token={accountToken} />
    {/if}
  {/key}
{:else if !user}
  {#if error}<p class="error" role="alert">{$text(error)}</p>{/if}
  <Login tokenOnly={compact} on:authenticated={async (event) => { user = event.detail; setLanguage(user.language, false); await loadDraftCount(); await flushPendingNotificationTask(); }} />
{:else if view === 'focus'}
  <Focus
    {compact}
    taskVersion={focusTaskVersion}
    sessionScope={focusScope}
    on:openTask={(event) => openTask(event.detail)}
    on:createBlocker={(event) => createBlocker(event.detail)}
    on:end={endFocus}
  />
{:else}
  <div class="app-shell" class:sidebar-hidden={sidebarHidden} class:phonebox={compact}>
    {#if !compact}
    <header class="topbar">
      <button class="brand" on:click={() => navigate('next')}><span class="brand-mark small">✓</span><strong>{$t('ui.app.nextTask')}</strong></button>
      <AppButton variant="primary" className="new-task-button" on:click={() => (quickCaptureOpen = true)}>+ <span>{$t('ui.app.newTask')}</span></AppButton>
      <div class="account">
        <NotificationsBell on:openNotification={(event) => void openNotificationTask(event.detail.taskId)} />
        <span>{user.display_name}</span>
        <AppButton on:click={logout}>{$t('ui.app.signOut')}</AppButton>
      </div>
    </header>
    <aside class="sidebar" id="desktop-sidebar">
      <AppButton className="sidebar-toggle" aria-label={$t(sidebarHidden ? 'ui.app.showSidebar' : 'ui.app.hideSidebar')} title={$t(sidebarHidden ? 'ui.app.showSidebar' : 'ui.app.hideSidebar')} aria-expanded={!sidebarHidden} aria-controls="sidebar-navigation" on:click={() => (sidebarHidden = !sidebarHidden)}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 7h12M6 12h12M6 17h12" /></svg>
      </AppButton>
      <nav id="sidebar-navigation" aria-label={$t('ui.app.primaryNavigation')}>
        {#each nav as item}
          <button class:active={view === item.id} aria-current={view === item.id ? 'page' : undefined} on:click={() => navigate(item.id)}>
            <span>{item.icon}</span>{item.label}
            {#if item.id === 'drafts' && draftCount > 0}<span class="draft-count">{draftCount}</span>{/if}
          </button>
        {/each}
      </nav>
    </aside>
    {/if}
    <main class="content">
      {#if error}<p class="error">{$text(error)}</p>{/if}
        {#key `${view}-${refreshKey}`}
          {#if view === 'next'}<Next {compact} userId={user.id} on:openTask={(event) => openTask(event.detail)} on:createBlocker={(event) => createBlocker(event.detail)} on:startFocus={(event) => startFocus(event.detail)} />
          {:else if view === 'tasks'}<Tasks on:openTask={(event) => openTask(event.detail)} on:createBlocker={(event) => createBlocker(event.detail)} />
          {:else if view === 'drafts'}<Drafts on:openTask={(event) => openTask(event.detail)} />
          {:else if view === 'tags'}<Tags bind:this={tagsPage} {targetTagId} />
          {:else}<Settings {user} on:shortcuts={() => (shortcutHelpOpen = true)} />{/if}
        {/key}
    </main>
    {#if !compact}<nav class="mobile-nav" aria-label={$t('ui.app.primaryNavigation')}>
      {#each nav as item}
        <button class:active={view === item.id} aria-current={view === item.id ? 'page' : undefined} on:click={() => navigate(item.id)}>
          <span class="mobile-nav-icon">{item.icon}{#if item.id === 'drafts' && draftCount > 0}<b>{draftCount}</b>{/if}</span>
          <small>{item.label}</small>
        </button>
      {/each}
    </nav>{/if}
  </div>
{/if}

{#if quickCaptureOpen}<QuickCapture on:close={() => (quickCaptureOpen = false)} on:saved={quickCaptureSaved} />{/if}

{#if editorTaskId !== null}
  {#key editorTaskId}
    <TaskEditor
      taskId={editorTaskId}
      initialBlockerTitle={editorBlockerTitle}
      on:close={() => (editorTaskId = null)}
      on:changed={taskEditorChanged}
      on:saved={taskEditorSaved}
      on:deleted={taskEditorDeleted}
      on:openTask={(event) => openTask(event.detail)}
    />
  {/key}
{/if}

{#if shortcutHelpOpen}<KeyboardHelp on:close={() => (shortcutHelpOpen = false)} />{/if}

<style>
  .widget-account { display: flex; align-items: center; justify-content: flex-end; gap: .75rem; width: min(100%, 50rem); margin: 0 auto; padding: .5rem .75rem; color: var(--muted); font-size: .8rem; }
  .widget-account :global(.app-button) { min-height: 2.75rem; }
  .app-shell.phonebox { display: block; }
  .phonebox .content { width: min(100%, 50rem); margin: 0 auto; padding: .75rem; }
  .phonebox :global(.app-button), .phonebox :global(.task-action) { min-height: 2.75rem; }
  .signed-out-language { display: flex; justify-content: flex-end; padding: 1rem 1rem 0; }
  .signed-out-language + :global(.login-page) { min-height: calc(100vh - 4rem); }
  :global(.new-task-button) { flex: 0 0 auto; white-space: nowrap; padding: .55rem .75rem; }
  .draft-count { margin-left: auto; min-width: 1.35rem; border-radius: 999px; background: #e9eee9; padding: .08rem .38rem; color: var(--forest-2); font-size: .68rem; font-weight: 800; text-align: center; }
  .mobile-nav-icon { position: relative; }
  .mobile-nav-icon b { position: absolute; top: -.45rem; right: -.7rem; min-width: 1rem; border-radius: 999px; background: var(--forest); padding: .02rem .25rem; color: #fff; font-size: .55rem; line-height: 1rem; }

  @media (max-width: 760px) {
    :global(.new-task-button span) { display: none; }
    :global(.new-task-button) { padding: .5rem .65rem; }
  }
</style>
