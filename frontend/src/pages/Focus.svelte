<script lang="ts">
  import { t, text, rich, localized, message, errorMessage, type Message } from '../lib/i18n';
  import { createEventDispatcher, onDestroy, onMount } from 'svelte';
  import { api, ApiError } from '../lib/api/client';
  import AppButton from '../lib/components/AppButton.svelte';
  import type {
    NextScope,
    PomodoroPhase,
    PomodoroSession,
    PomodoroSettings,
    Tag,
    Task
  } from '../lib/api/types';
  import FocusBreakPrompt from '../lib/components/FocusBreakPrompt.svelte';
  import FocusNotes from '../lib/components/FocusNotes.svelte';
  import FocusQueue from '../lib/components/FocusQueue.svelte';
  import FocusScope from '../lib/components/FocusScope.svelte';
  import TaskCard from '../lib/components/TaskCard.svelte';
  import ScoringWarning from '../lib/components/ScoringWarning.svelte';
  import { cleanTagScope, emptyTagScope, sameTagScope } from '../lib/tagScope';
  import { closeAudio, ensureAudioContext, playAlarmSound, playNotificationSound } from '../lib/focusSounds';
  import { focusDescriptionSaves } from '../lib/focusDescriptionSaves';

  type BlockedFilter = '' | 'false' | 'true';
  type TaskResolution = 'finished' | 'blocked';
  type DescriptionSaveState = 'idle' | 'saving' | 'saved' | 'error';

  export let taskVersion = 0;
  export let sessionScope: NextScope = { include_tag_ids: [], exclude_tag_ids: [], tag_match: 'all' };

  const dispatch = createEventDispatcher<{ openTask: number; end: void; createBlocker: { taskId: number; title: string } }>();
  const baseDocumentTitle = typeof document === 'undefined' ? $t('ui.app.nextTask') : document.title;

  let settings: PomodoroSettings | null = null;
  let MarkdownEditor: typeof import('../lib/components/MarkdownEditor.svelte').default;
  let session: PomodoroSession | null = null;
  let tags: Tag[] = [];
  let currentTask: Task | null = null;
  let sessionTasks: Task[] = [];
  let taskListBlocked: BlockedFilter = '';
  let phase: PomodoroPhase = 'focus';
  let running = false;
  let ringing = false;
  let remainingSeconds = 0;
  let deadline = 0;
  let serverClockOffset = 0;
  let shortBreaksTaken = 0;
  let loading = true;
  let selecting = false;
  let findingScopedTask = false;
  let listLoading = false;
  let unblockingTaskId: number | null = null;
  let breakPrompt: TaskResolution | null = null;
  let error: Message = '';
  let timer: number;
  let pollTimer: number;
  let syncInFlight = false;
  let mounted = false;
  let sessionRevision = 0;
  let initializedSession = false;
  let lastAlarmAt = 0;
  let seenTaskVersion = taskVersion;
  let editingScope = false;
  let scopeSaving = false;
  let scopeConflict = false;
  let scopeDraft: NextScope = emptyTagScope();
  let scopeBase: NextScope = emptyTagScope();
  let pinnedOutsideScope = false;
  let scopeCheckRequest = 0;
  let listRequest = 0;

  $: activeScope = session?.scope ?? sessionScope;

  let descriptionDraft = '';
  let descriptionSaveState: DescriptionSaveState = 'idle';
  let descriptionSaveError: unknown = null;

  function durationSeconds(targetPhase: PomodoroPhase = phase): number {
    if (!settings) return 0;
    if (targetPhase === 'focus') return settings.focus_minutes * 60;
    if (targetPhase === 'short-break') return settings.short_break_minutes * 60;
    return settings.long_break_minutes * 60;
  }

  function formatTime(total: number): string {
    const minutes = Math.floor(total / 60);
    const seconds = total % 60;
    return `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
  }

  function phaseLabel(): string {
    if (phase === 'focus') return $t('ui.focus.focusPhase');
    if (phase === 'long-break') return $t('ui.focus.longBreak');
    return $t('ui.focus.shortBreak');
  }

  function startLabel(): string {
    if (phase === 'focus') return $t('ui.focus.startFocus');
    if (phase === 'long-break') return $t('ui.focus.startLongBreak');
    return $t('ui.focus.startShortBreak');
  }

  function tabStateLabel(): string {
    if (ringing) return $t('ui.pomodoroSettings.alarm');
    if (phase === 'focus') return running ? $t('ui.pomodoroLauncher.focus') : $t('ui.focus.focusReady');
    if (phase === 'long-break') return running ? $t('ui.pomodoroLauncher.longBreak') : $t('ui.focus.longBreakReady');
    return running ? $t('ui.focus.break') : $t('ui.focus.breakReady');
  }

  function nextBreakLabel(): string {
    if (!settings) return $t('ui.focus.startBreak');
    return shortBreaksTaken >= settings.short_breaks_before_long ? $t('ui.focus.startLongBreak') : $t('ui.focus.startShortBreak');
  }

  async function applySession(next: PomodoroSession, announceCompletion = true) {
    const revision = ++sessionRevision;
    const previousSession = session;
    const scopeChanged = !!previousSession && !sameTagScope(previousSession.scope, next.scope);
    const taskChanged = next.task_id !== currentTask?.id;
    session = next;
    phase = next.phase;
    running = next.state === 'running';
    ringing = next.state === 'ringing';
    shortBreaksTaken = next.short_breaks_taken;
    serverClockOffset = Date.parse(next.server_now) - Date.now();
    deadline = next.ends_at ? Date.parse(next.ends_at) : 0;
    remainingSeconds = running && deadline
      ? Math.max(0, Math.ceil((deadline - (Date.now() + serverClockOffset)) / 1000))
      : ringing ? 0 : durationSeconds(next.phase);

    if (next.task_id !== currentTask?.id) {
      if (next.task_id === null) {
        setCurrentTask(null);
      } else {
        try {
          const loaded = await api.task(next.task_id);
          if (mounted && sessionRevision === revision && session?.task_id === next.task_id) setCurrentTask(loaded);
        } catch {
          if (mounted && sessionRevision === revision && session?.task_id === next.task_id) setCurrentTask(null);
        }
      }
    }

    if (!mounted || sessionRevision !== revision) return;

    if (scopeChanged) {
      if (editingScope && !sameTagScope(scopeBase, next.scope)) scopeConflict = true;
      await refreshScopeView();
    } else if (taskChanged) {
      await refreshPinnedScope();
    }

    if (
      announceCompletion &&
      initializedSession &&
      previousSession?.state === 'running' &&
      previousSession.ends_at !== null &&
      Date.parse(previousSession.ends_at) <= Date.parse(next.server_now) &&
      next.state === 'ready' &&
      previousSession.phase !== next.phase
    ) {
      playNotificationSound(previousSession.phase);
    }
    initializedSession = true;
  }

  async function syncSession() {
    if (syncInFlight || selecting) return;
    syncInFlight = true;
    const revision = sessionRevision;
    try {
      const latest = await api.pomodoroSession();
      if (!mounted || selecting || revision !== sessionRevision) return;
      if (!latest) {
        dispatch('end');
        return;
      }
      const lostPinnedTask = !!currentTask && latest.task_id === null;
      await applySession(latest);
      if (lostPinnedTask && !selecting) {
        await selectNextTask();
        await loadSessionTasks();
      }
    } catch (reason) {
      error = errorMessage(reason, 'ui.focus.couldNotSynchronizeThePomodoroSession');
    } finally {
      syncInFlight = false;
    }
  }

  function scopeParams(scope: NextScope) {
    return {
      include_tag_id: scope.include_tag_ids,
      exclude_tag_id: scope.exclude_tag_ids,
      tag_match: scope.tag_match
    };
  }

  async function refreshPinnedScope() {
    const pinnedId = currentTask?.id;
    const request = ++scopeCheckRequest;
    if (!pinnedId) {
      pinnedOutsideScope = false;
      return;
    }
    try {
      const matching = await api.tasks({ finished: false, ...scopeParams(session?.scope ?? sessionScope) });
      if (request === scopeCheckRequest && currentTask?.id === pinnedId) {
        pinnedOutsideScope = !matching.some((task) => task.id === pinnedId);
      }
    } catch (reason) {
      if (request === scopeCheckRequest) error = errorMessage(reason, 'ui.focus.couldNotCheckThePinnedTaskScope');
    }
  }

  async function refreshScopeView() {
    try {
      tags = await api.tags();
    } catch (reason) {
      error = errorMessage(reason, 'ui.focus.couldNotLoadSessionTags');
    }
    await Promise.all([loadSessionTasks(), refreshPinnedScope()]);
  }

  function openScopeEditor() {
    if (!session) return;
    scopeBase = cleanTagScope(session.scope);
    scopeDraft = cleanTagScope(session.scope);
    scopeConflict = false;
    editingScope = true;
  }

  function closeScopeEditor() {
    editingScope = false;
    scopeConflict = false;
  }

  async function saveScope() {
    if (!session || scopeSaving || scopeConflict) return;
    if (sameTagScope(scopeDraft, scopeBase)) {
      closeScopeEditor();
      return;
    }
    scopeSaving = true;
    error = '';
    try {
      const updated = await api.updatePomodoroSessionScope(scopeDraft, scopeBase);
      editingScope = false;
      await applySession(updated, false);
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 409) {
        scopeConflict = true;
        try {
          const latest = await api.pomodoroSession();
          if (latest) await applySession(latest, false);
        } catch (syncReason) {
          error = errorMessage(syncReason, 'ui.focus.couldNotLoadTheLatestSessionScope');
        }
      } else {
        error = errorMessage(reason, 'ui.focus.couldNotSaveSessionScope');
      }
    } finally {
      scopeSaving = false;
    }
  }

  function syncDescription(id: number) {
    if (currentTask?.id !== id) return;
    const draft = focusDescriptionSaves.get(id);
    if (!draft) return;
    descriptionDraft = draft.value;
    descriptionSaveState = draft.state;
    descriptionSaveError = draft.error;
  }

  function setCurrentTask(task: Task | null) {
    if (currentTask && currentTask.id !== task?.id) focusDescriptionSaves.flush(currentTask.id);
    currentTask = task;
    if (task) {
      focusDescriptionSaves.open(task.id, task.description);
      syncDescription(task.id);
    } else {
      descriptionDraft = '';
      descriptionSaveState = 'idle';
      descriptionSaveError = null;
    }
  }

  function rankedTasksForScope(scope: NextScope) {
    return api.tasks({
      finished: false,
      blocked: false,
      actionable: true,
      ...scopeParams(scope)
    });
  }

  async function selectNextTask() {
    if (selecting) return;
    selecting = true;
    sessionRevision++;
    error = '';
    try {
      const ranked = await rankedTasksForScope(session?.scope ?? sessionScope);
      if (!mounted) return;
      const selected = ranked[0] ?? null;
      scopeCheckRequest++;
      pinnedOutsideScope = false;
      if (session) {
        const updated = await api.updatePomodoroSessionTask(selected?.id ?? null);
        if (mounted) { sessionRevision++; session = updated; }
      }
      if (!mounted) return;
      const latest = selected ? await api.task(selected.id) : null;
      if (mounted) setCurrentTask(latest);
    } catch (reason) {
      error = errorMessage(reason, 'ui.focus.couldNotSelectTheNextTask');
    } finally {
      selecting = false;
    }
  }

  async function findCorrectlyScopedTask() {
    if (!session || findingScopedTask) return;
    findingScopedTask = true;
    error = '';
    const scope = cleanTagScope(session.scope);
    try {
      const ranked = await rankedTasksForScope(scope);
      if (!sameTagScope(scope, session?.scope ?? sessionScope)) {
        error = message('ui.focus.theSessionScopeChangedFindACorrectlyScoped');
      } else if (!ranked.length) {
        error = message('ui.focus.noActionableTaskMatchesThisSessionScopeEdit');
      } else {
        if (await focusTask(ranked[0])) void loadSessionTasks();
      }
    } catch (reason) {
      error = errorMessage(reason, 'ui.focus.couldNotFindACorrectlyScopedTask');
    } finally {
      findingScopedTask = false;
    }
  }

  async function focusTask(task: Task): Promise<boolean> {
    if (selecting || task.finished_at || task.current_block || task.abandoned_by_task_id) return false;
    selecting = true;
    sessionRevision++;
    try {
      const updatedSession = await api.updatePomodoroSessionTask(task.id);
      if (!mounted) return false;
      const revision = ++sessionRevision;
      session = updatedSession;
      const latest = await api.task(task.id);
      if (!mounted || revision !== sessionRevision || session?.task_id !== task.id) return false;
      setCurrentTask(latest);
      scopeCheckRequest++;
      pinnedOutsideScope = false;
      error = '';
      return true;
    } catch (reason) {
      error = errorMessage(reason, 'ui.focus.couldNotChangeThePomodoroTask');
      return false;
    } finally {
      selecting = false;
    }
  }

  async function loadSessionTasks() {
    const request = ++listRequest;
    listLoading = true;
    try {
      const ranked = await api.tasks({
        finished: false,
        blocked: taskListBlocked,
        actionable: true,
        ...scopeParams(session?.scope ?? sessionScope)
      });
      if (request === listRequest) sessionTasks = ranked;
    } catch (reason) {
      if (request === listRequest) error = errorMessage(reason, 'ui.focus.couldNotLoadSessionTasks');
    } finally {
      if (request === listRequest) listLoading = false;
    }
  }

  async function unblockListedTask(task: Task) {
    if (!task.current_block || unblockingTaskId !== null) return;
    if (task.active_blocks.length > 1) {
      dispatch('openTask', task.id);
      return;
    }
    unblockingTaskId = task.id;
    error = '';
    try {
      await api.unblockOne(task.id, task.active_blocks[0].id);
      await loadSessionTasks();
    } catch (reason) {
      error = errorMessage(reason, 'ui.focus.couldNotUnblockTask');
    } finally {
      unblockingTaskId = null;
    }
  }

  function scheduleDescriptionSave(value: string) {
    if (!currentTask) return;
    focusDescriptionSaves.edit(currentTask.id, value);
  }

  function flushDescriptionSave() {
    if (!currentTask) return;
    focusDescriptionSaves.flush(currentTask.id, descriptionSaveState === 'error' && !(descriptionSaveError instanceof ApiError && descriptionSaveError.status === 409));
  }

  async function resolveDescription(keepDraft: boolean) {
    const taskId = currentTask?.id;
    if (!taskId) return;
    try {
      const latest = await api.task(taskId);
      if (currentTask?.id === taskId) focusDescriptionSaves.resolve(taskId, latest.description, keepDraft);
    } catch (reason) {
      error = errorMessage(reason, 'ui.focus.couldNotSaveDescription');
    }
  }

  async function startCurrentPeriod() {
    if (!settings || running || ringing) return;
    ensureAudioContext();
    if (phase === 'focus' && !currentTask) await selectNextTask();

    if (phase === 'focus' && currentTask) {
      try {
        const taskId = currentTask.id;
        const revision = focusDescriptionSaves.get(taskId)?.revision;
        const updated = await api.updateTask(taskId, { last_worked_at: new Date().toISOString() });
        if (currentTask?.id === taskId && focusDescriptionSaves.get(taskId)?.revision === revision) setCurrentTask(updated);
        sessionTasks = sessionTasks.map((task) => task.id === updated.id ? updated : task);
        void loadSessionTasks();
      } catch (reason) {
        error = errorMessage(reason, 'ui.focus.couldNotRecordTaskWork');
        return;
      }
    }

    try {
      await applySession(await api.startPomodoroPeriod(), false);
    } catch (reason) {
      error = errorMessage(reason, 'ui.focus.couldNotStartThePomodoroPeriod');
    }
  }

  async function cutPeriodShort() {
    if (!running) return;
    try {
      await applySession(await api.skipPomodoroPeriod(), false);
      breakPrompt = null;
      if (phase === 'focus' && !currentTask) await selectNextTask();
    } catch (reason) {
      error = errorMessage(reason, 'ui.focus.couldNotEndThePomodoroPeriod');
    }
  }

  function tick() {
    if (ringing && session) {
      if (Date.now() - lastAlarmAt >= 1100) {
        lastAlarmAt = Date.now();
        playAlarmSound(session.phase);
      }
      return;
    }
    if (!running || !deadline) return;
    remainingSeconds = Math.max(
      0,
      Math.ceil((deadline - (Date.now() + serverClockOffset)) / 1000)
    );
    if (remainingSeconds === 0) void syncSession();
  }

  async function startBreakAfterTask() {
    breakPrompt = null;
    try {
      await applySession(await api.skipPomodoroPeriod(), false);
      await startCurrentPeriod();
    } catch (reason) {
      error = errorMessage(reason, 'ui.focus.couldNotStartTheBreak');
    }
  }

  async function dismissAlarm() {
    try {
      await applySession(await api.dismissPomodoroAlarm(), false);
      lastAlarmAt = 0;
      if (phase === 'focus' && !currentTask) await selectNextTask();
    } catch (reason) {
      error = errorMessage(reason, 'ui.focus.couldNotDismissTheAlarm');
    }
  }

  async function endSession() {
    try {
      await api.endPomodoroSession();
      dispatch('end');
    } catch (reason) {
      error = errorMessage(reason, 'ui.focus.couldNotEndThePomodoroSession');
    }
  }

  async function handleTaskChanged(updated: Task) {
    if (!currentTask || updated.id !== currentTask.id || !settings) return;

    if (updated.abandoned_by_task_id) {
      setCurrentTask(null);
      await selectNextTask();
      return;
    }

    if (updated.current_block || updated.finished_at) {
      const shouldAskForBreak = running && phase === 'focus';
      const resolution: TaskResolution = updated.current_block ? 'blocked' : 'finished';
      setCurrentTask(null);
      await selectNextTask();
      if (shouldAskForBreak) breakPrompt = resolution;
      return;
    }

    setCurrentTask(updated);
  }

  async function handlePinnedTaskChanged(updated: Task) {
    await handleTaskChanged(updated);
    await loadSessionTasks();
    await refreshPinnedScope();
  }

  async function reconcileExternalTaskChange() {
    if (!currentTask) {
      await selectNextTask();
      await loadSessionTasks();
      return;
    }

    const taskId = currentTask.id;
    try {
      const revision = focusDescriptionSaves.get(taskId)?.revision;
      const refreshed = await api.task(taskId);
      if (currentTask?.id !== taskId) return;
      if (refreshed.finished_at || refreshed.current_block || refreshed.abandoned_by_task_id) {
        await handleTaskChanged(refreshed);
      } else {
        if (focusDescriptionSaves.get(taskId)?.revision === revision) setCurrentTask(refreshed);
      }
    } catch (reason) {
      if (currentTask?.id !== taskId) return;
      error = errorMessage(reason, 'ui.focus.couldNotLoadSessionTasks');
      return;
    }
    await loadSessionTasks();
    await refreshPinnedScope();
  }

  $: if (taskVersion !== seenTaskVersion) {
    seenTaskVersion = taskVersion;
    void reconcileExternalTaskChange();
  }

  $: if (typeof document !== 'undefined') {
    document.title = $t('ui.focus.nextTask', { value1: formatTime(remainingSeconds), value2: tabStateLabel() });
  }

  onMount(() => {
    mounted = true;
    const unsubscribeDescriptions = focusDescriptionSaves.subscribe(syncDescription);
    timer = window.setInterval(tick, 250);
    pollTimer = window.setInterval(() => void syncSession(), 1500);
    void (async () => {
      try {
        const [loadedSettings, existingSession, loadedTags, editor] = await Promise.all([
          api.pomodoroSettings(),
          api.pomodoroSession(),
          api.tags(),
          import('../lib/components/MarkdownEditor.svelte')
        ]);
        MarkdownEditor = editor.default;
        settings = loadedSettings;
        tags = loadedTags;
        const activeSession = existingSession ?? await api.createPomodoroSession({
          tag_id: null,
          scope: sessionScope
        });
        await applySession(activeSession, false);
        if (phase === 'focus' && !currentTask) await selectNextTask();
        await loadSessionTasks();
        await refreshPinnedScope();
      } catch (reason) {
        error = errorMessage(reason, 'ui.focus.couldNotStartFocusMode');
      } finally {
        loading = false;
      }
    })();

    return () => {
      window.clearInterval(timer);
      window.clearInterval(pollTimer);
      document.title = baseDocumentTitle;
      closeAudio();
      unsubscribeDescriptions();
    };
  });

  onDestroy(() => {
    mounted = false;
    sessionRevision++;
    if (currentTask) focusDescriptionSaves.flush(currentTask.id);
  });
</script>

<div class:break-mode={phase !== 'focus'} class="focus-screen">
  <header class="focus-header">
    <div class="focus-brand"><span class="focus-dot"></span><strong>{$t('ui.app.nextTask')}</strong></div>
    <div class="focus-header-actions">
      {#if phase === 'focus'}
        <AppButton on:click={() => dispatch('openTask', 0)}>{$t('ui.focus.newTask')}</AppButton>
      {/if}
      <AppButton on:click={endSession}>{$t('ui.focus.endSession')}</AppButton>
    </div>
  </header>

  <main class="focus-content">
    <div class="phase-chip">{$localized(phaseLabel())}</div>
    <div class="timer" aria-live="polite">{$localized(formatTime(remainingSeconds))}</div>

    <div class="period-controls">
      {#if ringing}
        <span class="running-label alarm-label">{$t('ui.focus.alarmRinging')}</span>
        <AppButton variant="primary" className="period-button" on:click={dismissAlarm}>{$t('ui.focus.dismissAlarm')}</AppButton>
      {:else if running}
        <span class="running-label">{$t('ui.focus.running')}</span>
        <AppButton className="period-button" on:click={cutPeriodShort}>
          {phase === 'focus' ? $t('ui.focus.endFocusEarly') : $t('ui.focus.endBreakEarly')}
        </AppButton>
      {:else}
        <AppButton variant="primary" className="period-button" disabled={loading || selecting} on:click={startCurrentPeriod}>
          {$localized(startLabel())}
        </AppButton>
      {/if}
    </div>

    {#if settings}
      <div class="cycle-dots" aria-label={$t('ui.focus.shortBreaksBeforeTheNextLongBreak', { value1: shortBreaksTaken })}>
        {#each Array(settings.short_breaks_before_long) as _, index}
          <span class:done={index < shortBreaksTaken}></span>
        {/each}
        <span class="long-dot" title={$t('ui.pomodoroLauncher.longBreak')}></span>
      </div>
    {/if}

    <FocusScope
      {tags}
      scope={activeScope}
      bind:draft={scopeDraft}
      editing={editingScope}
      disabled={!session}
      saving={scopeSaving}
      conflict={scopeConflict}
      on:edit={openScopeEditor}
      on:close={closeScopeEditor}
      on:save={saveScope}
    />

    {#if pinnedOutsideScope && currentTask}
      <p class="scope-warning" role="status">
        {@html $rich('ui.focus.outsideScope', {title: currentTask.title})}
        <button type="button" disabled={findingScopedTask} on:click={findCorrectlyScopedTask}>
          {findingScopedTask ? $t('ui.focus.findingCorrectlyScopedTask') : $t('ui.focus.findCorrectlyScopedTask')}
        </button>
      </p>
    {/if}

    {#if error}<p class="error" role="alert">{$text(error)}</p>{/if}
    <ScoringWarning message={sessionTasks[0]?.scoring_warning ?? currentTask?.scoring_warning ?? null} />

    {#if loading}
      <section class="focus-placeholder">{$t('ui.focus.preparingYourPomodoroSession')}</section>
    {:else if phase === 'focus'}
      <section class="focus-task-area">
        <div class="focus-task-heading">
          <div>
            <p class="eyebrow">{$t('ui.focus.yourTaskForThisSession')}</p>
            <h1>{currentTask ? $t('ui.focus.focusOnThis') : $t('ui.focus.nothingActionableRightNow')}</h1>
          </div>
          {#if currentTask}<span class="locked-task">{$t('ui.focus.currentPomodoroTask')}</span>{/if}
        </div>

        {#if selecting}
          <div class="focus-placeholder">{$t('ui.focus.rankingYourTasks')}</div>
        {:else if currentTask}
          <TaskCard
            task={currentTask}
            on:changed={(event) => handlePinnedTaskChanged(event.detail)}
            on:open={(event) => dispatch('openTask', event.detail)}
            on:createBlocker={(event) => dispatch('createBlocker', event.detail)}
            on:error={(event) => (error = event.detail)}
          />

          <FocusNotes
            taskId={currentTask.id}
            bind:value={descriptionDraft}
            saveState={descriptionSaveState}
            saveError={descriptionSaveError}
            editor={MarkdownEditor}
            on:edit={(event) => scheduleDescriptionSave(event.detail)}
            on:flush={flushDescriptionSave}
            on:resolve={(event) => void resolveDescription(event.detail)}
          />

          <p class="session-rule">
            {$t('ui.focus.thisTaskStaysPinnedAcrossFocusAndBreak')}
          </p>
        {:else}
          <div class="empty-focus">
            <p>{$t('ui.focus.noUnfinishedUnblockedTasksAreAvailableInThis')}</p>
            <AppButton variant="primary" on:click={() => dispatch('openTask', 0)}>{$t('ui.focus.createATask')}</AppButton>
          </div>
        {/if}

      </section>
    {:else}
      <section class="break-card">
        <div class="break-icon" aria-hidden="true">☕</div>
        <h1>{running ? $t('ui.focus.takeYourBreak') : $t('ui.focus.breakReadyWhenYouAre')}</h1>
        <p>
          {#if running}
            {$t('ui.focus.stepAwayUntilTheTimerEndsOrEnd')}
          {:else}
            {$t('ui.focus.theBreakTimerWillNotStartUntilYou')}
          {/if}
        </p>
        {#if currentTask}
          <p class="pinned-note">{@html $rich('ui.focus.pinnedForNext', {title: currentTask.title})}</p>
        {:else}
          <p class="pinned-note">{$t('ui.focus.yourNextTaskWillBeRankedWithinThis')}</p>
        {/if}
      </section>
    {/if}

    {#if !loading}
      <FocusQueue
        tasks={sessionTasks}
        currentTaskId={currentTask?.id ?? null}
        loading={listLoading}
        busyTaskId={unblockingTaskId}
        bind:blocked={taskListBlocked}
        on:filter={loadSessionTasks}
        on:open={(event) => dispatch('openTask', event.detail)}
        on:focus={(event) => focusTask(event.detail)}
        on:unblock={(event) => unblockListedTask(event.detail)}
      />
    {/if}
  </main>

  {#if breakPrompt}
    <FocusBreakPrompt
      resolution={breakPrompt}
      breakLabel={nextBreakLabel()}
      on:keep={() => (breakPrompt = null)}
      on:start={startBreakAfterTask}
    />
  {/if}
</div>

<style>
  .focus-screen {
    min-height: 100vh;
    background: radial-gradient(circle at top, #f5efe1 0, #f7f5ee 38%, #efede6 100%);
    color: var(--ink);
  }

  .focus-screen.break-mode { background: radial-gradient(circle at top, #e8f0ec 0, #f4f6f2 42%, #ecefe9 100%); }

  .focus-header {
    display: flex;
    max-width: 980px;
    margin: 0 auto;
    align-items: center;
    justify-content: space-between;
    gap: 1rem;
    padding: 1rem 1.25rem;
  }

  .focus-brand,
  .focus-header-actions,
  .period-controls { display: flex; align-items: center; gap: .65rem; }

  .focus-dot {
    width: .72rem;
    height: .72rem;
    border-radius: 50%;
    background: #a65038;
    box-shadow: 0 0 0 .3rem rgba(166, 80, 56, .12);
  }

  .focus-content {
    width: min(900px, calc(100% - 2rem));
    margin: 0 auto;
    padding: 2rem 0 4rem;
    text-align: center;
  }

  .phase-chip {
    display: inline-flex;
    border: 1px solid rgba(120, 80, 60, .18);
    border-radius: 999px;
    background: rgba(255, 255, 255, .62);
    color: #8e4b37;
    padding: .35rem .7rem;
    font-size: .72rem;
    font-weight: 900;
    letter-spacing: .12em;
  }

  .break-mode .phase-chip { color: var(--forest-2); }

  .timer {
    margin-top: .5rem;
    font-size: clamp(4.5rem, 13vw, 8.5rem);
    font-weight: 800;
    letter-spacing: -.06em;
    line-height: 1;
    font-variant-numeric: tabular-nums;
  }

  .period-controls { justify-content: center; margin-top: 1rem; }
  :global(.period-button) { min-width: 9rem; }

  .running-label {
    border-radius: 999px;
    background: rgba(166, 80, 56, .1);
    color: #8e4b37;
    padding: .34rem .58rem;
    font-size: .72rem;
    font-weight: 800;
  }

  .break-mode .running-label { background: rgba(55, 95, 75, .1); color: var(--forest-2); }
  .break-mode .alarm-label,
  .alarm-label { background: #f6d7d1; color: #8d2f24; }

  .cycle-dots { display: flex; justify-content: center; gap: .4rem; margin: .85rem 0 .8rem; }
  .cycle-dots span { width: .48rem; height: .48rem; border-radius: 50%; background: #d4d0c5; }
  .cycle-dots span.done { background: #a65038; }
  .cycle-dots .long-dot { width: .7rem; border-radius: .2rem; background: #9daf9f; }

  .scope-warning button { border: 0; background: transparent; color: var(--forest-2); padding: .2rem; font-size: .78rem; font-weight: 750; text-decoration: underline; }
  .scope-warning button:disabled { opacity: .5; cursor: wait; }
  .scope-warning { width: min(100%, 38rem); margin: -1rem auto 1.5rem; border: 1px solid #deb98a; border-radius: .65rem; background: #fff4e7; padding: .65rem .8rem; font-size: .78rem; line-height: 1.5; text-align: left; }
  .focus-task-area { text-align: left; }

  .focus-task-heading {
    display: flex;
    align-items: flex-end;
    justify-content: space-between;
    gap: 1rem;
    margin-bottom: .8rem;
  }

  .focus-task-heading .eyebrow,
  .focus-task-heading h1 { margin: 0; }
  .focus-task-heading h1 { margin-top: .15rem; font-size: 1.45rem; }

  .locked-task {
    border-radius: 999px;
    background: #e9e5da;
    color: var(--muted);
    padding: .3rem .55rem;
    font-size: .72rem;
    font-weight: 700;
    white-space: nowrap;
  }

  .focus-placeholder,
  .empty-focus,
  .break-card {
    border: 1px solid rgba(100, 95, 80, .14);
    border-radius: .9rem;
    background: rgba(255, 255, 255, .7);
    padding: 2rem;
    box-shadow: 0 14px 40px rgba(65, 60, 50, .06);
  }

  .focus-task-area :global(.task-card .task-description),
  .focus-task-area :global(.task-card .description-toggle) { display: none; }

  .session-rule { margin: .65rem .2rem 0; color: var(--muted); font-size: .78rem; line-height: 1.45; }
  .empty-focus { text-align: center; }

  .break-card { max-width: 540px; margin: 2rem auto 0; }
  .break-icon { font-size: 2.4rem; }
  .break-card h1 { margin: .5rem 0 .35rem; }
  .break-card p { margin: 0 auto 1rem; color: var(--muted); line-height: 1.5; }
  .pinned-note { border-radius: .65rem; background: rgba(55, 95, 75, .07); padding: .7rem .8rem; }

  @media (max-width: 640px) {
    .focus-header { align-items: flex-start; }
    .focus-header-actions { flex-wrap: wrap; justify-content: flex-end; }
    .focus-content { padding-top: 1rem; }
    .focus-task-heading { align-items: flex-start; flex-direction: column; }
  }
</style>
