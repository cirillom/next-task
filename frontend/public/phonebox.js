(() => {
  'use strict';
  const base = new URL(document.currentScript.src).origin + '/api/phonebox';
  const $ = id => document.getElementById(id);
  const emptyScope = () => ({include_tag_ids:[], exclude_tag_ids:[], tag_match:'all'});
  const read = key => { try { return localStorage.getItem(key); } catch { return null; } };
  const write = (key, value) => { try { if (value === null) localStorage.removeItem(key); else localStorage.setItem(key, value); } catch { /* PhoneBox Custom HTML keeps credentials in memory. */ } };
  let token = read('next-task-widget-token') || '';
  let user, settings, session = null, tags = [], tasks = [], pinned = null;
  let scope = emptyScope(), copy = {}, busy = false, revision = 0, clockOffset = 0;
  let audioContext = null, lastAlarmAt = 0, syncing = false;
  const sounds = new Set();

  function message(text = '') { $('message').textContent = text; $('message').hidden = !text; }
  function soundControl() {
    $('enable-sound').hidden = audioContext?.state === 'running';
    $('enable-sound').disabled = typeof AudioContext === 'undefined';
    $('enable-sound').textContent = typeof AudioContext === 'undefined' ? copy.soundUnavailable : copy.enableSound;
  }
  function enableSound() {
    try {
      if (typeof AudioContext === 'undefined') return soundControl();
      if (!audioContext || audioContext.state === 'closed') {
        audioContext = new AudioContext();
        audioContext.onstatechange = soundControl;
      }
      if (audioContext.state === 'suspended') void audioContext.resume().catch(() => message(copy.soundUnavailable));
    } catch { message(copy.soundUnavailable); }
    soundControl();
  }
  function stopSound() {
    lastAlarmAt = 0;
    sounds.forEach(sound => sound.stop());
    sounds.clear();
  }
  function playSound(phase, alarm = false) {
    if (audioContext?.state !== 'running') return;
    const base = phase === 'focus' ? 740 : 620;
    const frequencies = alarm ? [base,base+180,base] : phase === 'focus' ? [660,880] : [880,660];
    const now = audioContext.currentTime;
    frequencies.forEach((frequency,index) => {
      const oscillator = audioContext.createOscillator(), gain = audioContext.createGain();
      const start = now + index * (alarm ? .16 : .17);
      oscillator.type = alarm && index % 2 === 0 ? 'square' : 'sine';
      oscillator.frequency.setValueAtTime(frequency,start);
      gain.gain.setValueAtTime(.0001,start);
      gain.gain.exponentialRampToValueAtTime(alarm ? .2 : .16,start+.015);
      gain.gain.exponentialRampToValueAtTime(.0001,start+(alarm ? .13 : .15));
      oscillator.connect(gain); gain.connect(audioContext.destination);
      sounds.add(oscillator);
      oscillator.onended = () => { sounds.delete(oscillator); oscillator.disconnect(); gain.disconnect(); };
      oscillator.start(start); oscillator.stop(start+(alarm ? .14 : .16));
    });
  }
  function applySession(next, announce) {
    const previous = session;
    session = next;
    if (session) clockOffset = Date.parse(session.server_now) - Date.now();
    if (session?.state !== 'ringing') stopSound();
    if (announce && previous?.state === 'running' && previous.ends_at && next?.state === 'ready' && previous.phase !== next.phase && Date.parse(previous.ends_at) <= Date.parse(next.server_now)) playSound(previous.phase);
    renderTime();
  }
  function signOut() {
    stopSound();
    if (audioContext) void audioContext.close().catch(() => {});
    audioContext = null;
    token = ''; revision++; user = null; settings = null; session = null; pinned = null; tasks = []; tags = [];
    $('recommendation').replaceChildren(); $('queue').replaceChildren();
    write('next-task-widget-token', null);
    $('widget').hidden = true; $('connect').hidden = false; $('token').value = '';
  }
  async function api(path, method = 'GET', body) {
    const usedToken = token;
    const response = await fetch(base + path, {
      method, credentials:'omit', headers:{Authorization:'Bearer ' + usedToken, ...(body === undefined ? {} : {'Content-Type':'application/json'})},
      ...(body === undefined ? {} : {body:JSON.stringify(body)})
    });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      if (response.status === 401 && token === usedToken) signOut();
      throw new Error(data.detail && typeof data.detail === 'string' ? data.detail : copy.failed);
    }
    return response.status === 204 ? null : response.json();
  }
  async function loadCopy(language) {
    copy = await fetch(base + '/copy/' + (language === 'pt-BR' ? 'pt-BR' : 'en'), {credentials:'omit'}).then(response => {
      if (!response.ok) throw new Error('Could not load widget text');
      return response.json();
    });
    document.documentElement.lang = language;
    document.querySelectorAll('[data-copy]').forEach(element => { element.textContent = copy[element.dataset.copy]; });
    document.querySelector('.menu summary').setAttribute('aria-label', copy.menu);
    $('end-session').title = copy.endSession;
    $('end-session').setAttribute('aria-label', copy.endSession);
  }
  function cleanScope(saved) {
    const valid = new Set(tags.map(tag => tag.id));
    const included = Array.isArray(saved?.include_tag_ids) ? saved.include_tag_ids.filter(id => valid.has(id)) : [];
    return {include_tag_ids:[...new Set(included)], exclude_tag_ids:[...new Set(Array.isArray(saved?.exclude_tag_ids) ? saved.exclude_tag_ids.filter(id => valid.has(id) && !included.includes(id)) : [])], tag_match:saved?.tag_match === 'any' ? 'any' : 'all'};
  }
  function colorTag(element, tag) {
    const background = /^#[0-9a-f]{6}$/i.test(tag.color) ? tag.color : '#73847c';
    const channels = [1,3,5].map(index => {
      const channel = parseInt(background.slice(index,index+2),16) / 255;
      return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
    });
    const brightness = channels[0]*0.2126 + channels[1]*0.7152 + channels[2]*0.0722;
    element.style.setProperty('--tag-bg',background);
    element.style.setProperty('--tag-fg',brightness <= 0.23 ? '#ffffff' : brightness >= 0.246 ? '#17231e' : '#000000');
  }
  function filterButtons() {
    for (const [container, field, other] of [['include-tags','include_tag_ids','exclude_tag_ids'],['exclude-tags','exclude_tag_ids','include_tag_ids']]) {
      $(container).replaceChildren(...tags.map(tag => {
        const button = document.createElement('button');
        button.type = 'button'; button.textContent = tag.display_name;
        colorTag(button,tag);
        button.setAttribute('aria-pressed', String(scope[field].includes(tag.id)));
        button.disabled = busy;
        button.onclick = () => changeScope({...scope, [field]:scope[field].includes(tag.id) ? scope[field].filter(id => id !== tag.id) : [...scope[field],tag.id], [other]:scope[other].filter(id => id !== tag.id)});
        return button;
      }));
    }
    document.querySelectorAll('[data-match]').forEach(button => {
      button.setAttribute('aria-pressed', String(button.dataset.match === scope.tag_match));
      button.disabled = busy;
    });
    $('filter-count').textContent = scope.include_tag_ids.length + scope.exclude_tag_ids.length || '';
    $('clear-filters').disabled = busy;
  }
  function taskButton(task) {
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'task-link'; button.title = copy.openOnPC;
    button.setAttribute('aria-label', task.title + ' · ' + copy.openOnPC);
    const title = document.createElement('span'); title.textContent = task.title;
    if (task.direct_tags.length) {
      const badges = document.createElement('span'); badges.className = 'task-tags';
      task.direct_tags.forEach(tag => {
        const badge = document.createElement('span'); badge.className = 'tag'; badge.textContent = tag.display_name;
        colorTag(badge,tag); badges.append(badge);
      });
      title.append(badges);
    }
    const score = document.createElement('span'); score.className = 'task-score';
    score.textContent = new Intl.NumberFormat(user?.language || 'en',{minimumFractionDigits:1,maximumFractionDigits:1}).format(task.ranking_score ?? task.score);
    score.title = copy.score + ': ' + score.textContent;
    const arrow = document.createElement('span'); arrow.className = 'open-arrow'; arrow.textContent = '↗'; arrow.setAttribute('aria-hidden','true');
    button.append(title,score,arrow);
    button.onclick = () => {
      if (!Number.isSafeInteger(task.id) || task.id < 1) return;
      if (typeof window.phonebox?.run === 'function') {
        window.phonebox.run('next-task-open',task.id);
        message(copy.requestedOnPC);
      } else if (window.top === window) {
        window.open('/#/tasks?task=' + task.id,'_blank','noopener,noreferrer');
      } else message(copy.bridgeNeeded);
    };
    return button;
  }
  function currentTask() { return pinned || tasks[0] || null; }
  function renderTime() {
    if (!settings) return;
    soundControl();
    const phase = session?.phase || 'focus';
    const duration = phase === 'focus' ? settings.focus_minutes : phase === 'short-break' ? settings.short_break_minutes : settings.long_break_minutes;
    const remaining = session?.state === 'running' ? Math.max(0,Math.ceil((Date.parse(session.ends_at) - Date.now() - clockOffset) / 1000)) : session?.state === 'ringing' ? 0 : duration * 60;
    $('time').textContent = String(Math.floor(remaining/60)).padStart(2,'0') + ':' + String(remaining%60).padStart(2,'0');
    $('phase').textContent = session?.state === 'ringing' ? copy.alarm : phase === 'focus' ? copy.focus : phase === 'short-break' ? copy.shortBreak : copy.longBreak;
    $('widget').classList.toggle('running',session?.state === 'running');
    $('period').textContent = session?.state === 'ringing' ? copy.dismiss : session?.state === 'running' ? (phase === 'focus' ? copy.endFocus : copy.endBreak) : copy.start;
    $('period').disabled = busy || (!session && !tasks.length);
    $('end-session').hidden = !session;
    $('end-session').disabled = busy;
    if ($('done-next')) $('done-next').disabled = busy;
  }
  function render() {
    renderTime(); filterButtons();
    const task = currentTask();
    const card = $('recommendation'); card.replaceChildren();
    const label = document.createElement('span'); label.className = 'task-label'; label.textContent = pinned ? copy.currentTask : copy.nextTask;
    card.append(label);
    if (task) {
      card.append(taskButton(task));
      const detail = document.createElement('div'); detail.className = 'task-detail';
      if (task.due_date) { const due = document.createElement('span'); due.textContent = copy.due + ' ' + task.due_date.split('-').reverse().join('/'); detail.append(due); }
      card.append(detail);
      const done = document.createElement('button'); done.id = 'done-next'; done.className = 'done-next'; done.textContent = copy.doneNext; done.disabled = busy;
      done.onclick = () => act(async () => {
        await api('/tasks/' + task.id + '/finish','POST');
        await refresh(false);
        const next = tasks[0];
        if (session) session = await api('/session/task','PUT',{task_id:next?.id ?? null});
        else if (next) session = await api('/session','POST',{tag_id:null,task_id:next.id,scope});
        if (next && session.state === 'ready' && session.phase === 'focus') await api('/session/start','POST');
      });
      card.append(done);
    } else { const empty = document.createElement('p'); empty.className = 'empty'; empty.textContent = copy.noTasks; card.append(empty); }
    const upcoming = tasks.filter(item => item.id !== task?.id);
    $('queue-count').textContent = upcoming.length;
    $('queue').replaceChildren(...upcoming.map(item => { const row = document.createElement('li'); row.append(taskButton(item)); return row; }));
    document.querySelector('.upcoming').hidden = !upcoming.length;
  }
  async function refresh(announce = true) {
    const request = ++revision;
    const nextSession = await api('/session');
    if (request !== revision || !token) return;
    applySession(nextSession,announce);
    const nextScope = nextSession ? nextSession.scope : scope;
    const query = new URLSearchParams({finished:'false',blocked:'false',actionable:'true',tag_match:nextScope.tag_match});
    nextScope.include_tag_ids.forEach(id => query.append('include_tag_id',id));
    nextScope.exclude_tag_ids.forEach(id => query.append('exclude_tag_id',id));
    const ranked = await api('/tasks?' + query);
    let selected = ranked.find(task => task.id === nextSession?.task_id) || null;
    if (nextSession?.task_id && !selected) selected = await api('/tasks/' + nextSession.task_id);
    if (selected?.finished_at || selected?.abandoned_by_task_id) selected = null;
    if (request !== revision || !token) return;
    tasks = ranked; pinned = selected; scope = nextScope;
    render();
  }
  async function act(action) {
    if (busy) return;
    enableSound();
    busy = true; revision++; message(); renderTime(); filterButtons();
    try { await action(); await refresh(false); }
    catch (error) { message(error.message || copy.failed); if (token) await refresh(false).catch(() => {}); }
    finally { busy = false; render(); }
  }
  async function changeScope(next) {
    await act(async () => {
      if (session) await api('/session/scope','PUT',{scope:next,expected_scope:session.scope});
      scope = next;
      write('next-task-scope:' + user.id,JSON.stringify(next));
    });
  }
  async function connect() {
    $('connect').querySelector('button').disabled = true; message();
    try {
      user = await api('/me');
      await loadCopy(user.language);
      [settings,tags] = await Promise.all([api('/settings'),api('/tags')]);
      let saved; try { saved = JSON.parse(read('next-task-scope:' + user.id)); } catch { saved = null; }
      scope = cleanScope(saved);
      await refresh(false);
      write('next-task-widget-token',token);
      $('token').value = ''; $('connect').hidden = true; $('widget').hidden = false;
    } catch (error) { signOut(); message(error.message || copy.failed); }
    finally { $('connect').querySelector('button').disabled = false; }
  }
  $('connect').querySelector('button').onclick = () => { if ($('token').reportValidity()) { enableSound(); token = $('token').value.trim(); void connect(); } };
  $('token').onkeydown = event => { if (event.key === 'Enter') $('connect').querySelector('button').click(); };
  $('sign-out').onclick = () => { signOut(); message(); };
  $('filter-toggle').onclick = () => { $('filters').hidden = !$('filters').hidden; $('filter-toggle').setAttribute('aria-expanded',String(!$('filters').hidden)); };
  $('clear-filters').onclick = () => changeScope(emptyScope());
  document.querySelectorAll('[data-match]').forEach(button => { button.onclick = () => changeScope({...scope,tag_match:button.dataset.match}); });
  $('enable-sound').onclick = enableSound;
  $('period').onclick = () => { if (session?.state === 'ringing') stopSound(); return act(async () => {
    if (!session) session = await api('/session','POST',{tag_id:null,task_id:tasks[0]?.id ?? null,scope});
    if (session.state === 'ready' && session.phase === 'focus' && !session.task_id && tasks[0]) session = await api('/session/task','PUT',{task_id:tasks[0].id});
    await api('/session/' + (session.state === 'ringing' ? 'dismiss' : session.state === 'running' ? 'skip' : 'start'),'POST');
  }); };
  $('end-session').onclick = () => { stopSound(); return act(() => api('/session','DELETE')); };
  async function sync() {
    if (!token || !user || busy || syncing) return;
    syncing = true;
    try { await refresh(); } catch (error) { message(error.message); }
    finally { syncing = false; }
  }
  setInterval(() => {
    renderTime();
    if (!busy && session?.state === 'ringing' && Date.now()-lastAlarmAt >= 1100) { lastAlarmAt = Date.now(); playSound(session.phase,true); }
    if (session?.state === 'running' && Date.parse(session.ends_at) <= Date.now()+clockOffset) void sync();
  },250);
  setInterval(() => { if (!document.hidden) void sync(); },1500);
  document.addEventListener('visibilitychange',() => { if (!document.hidden) void sync(); });
  window.addEventListener('pagehide',stopSound);
  void (async () => {
    try {
      await loadCopy(navigator.language === 'pt-BR' ? 'pt-BR' : 'en');
      if (token) await connect(); else $('connect').hidden = false;
    } catch (error) { $('connect').hidden = false; message(error.message); }
  })();
})();
