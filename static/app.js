'use strict';
const THEME_KEY = 'lapis-voice:theme';
const root = document.documentElement;
try { root.dataset.theme = localStorage.getItem(THEME_KEY) || 'system'; } catch { /* Storage is optional. */ }

document.addEventListener('DOMContentLoaded', () => {
  if (document.body.classList.contains('voice-docs')) {
    window.VoiceFaces?.mount(document.getElementById('guide-faces'));
    const links = [...document.querySelectorAll('.doc-index a')];
    const sections = links.map(link => document.getElementById(link.hash.slice(1)));
    function highlight() {
      const visible = sections.filter(section => section.getBoundingClientRect().top <= 96);
      const current = visible.at(-1) || sections[0];
      links.forEach((link, index) => {
        if (sections[index] === current) link.setAttribute('aria-current', 'location');
        else link.removeAttribute('aria-current');
      });
    }
    window.addEventListener('scroll', highlight, {passive:true});
    window.addEventListener('pageshow', highlight);
    highlight();
    return;
  }
  const control = window.VoiceControl;
  const el = id => document.getElementById(id);
  const text = (id, value) => { el(id).textContent = value; };
  const value = id => el(id).value.trim();
  const providers = {elevenlabs: 'ElevenLabs', openai: 'OpenAI Live (preview)', gemini: 'Gemini Live 1', duplex: 'Gemini Live Duplex 1 (beta)'};
  // Both Gemini models share one saved key.
  const accounts = {elevenlabs: 'ElevenLabs', openai: 'OpenAI Live (preview)', gemini: 'Google Gemini'};
  const accountOf = key => key === 'duplex' ? 'gemini' : key;
  const plain = key => providers[key].replace(/ \((preview|beta)\)/, '');
  const toolsOf = (s, key) => accountOf(key) === 'gemini' ? s.gemini_settings : s;
  let state, updated, saving = false, reading = false, revision = 0, timer, jobTimer, keyTimer, leftAt = 0;
  const choices = document.querySelectorAll('[data-theme-choice]');
  function theme() {
    for (const button of choices) button.setAttribute('aria-pressed', button.dataset.themeChoice === (root.dataset.theme || 'system'));
  }
  for (const button of choices) button.onclick = () => {
    root.dataset.theme = button.dataset.themeChoice;
    try { localStorage.setItem(THEME_KEY, root.dataset.theme); } catch { /* Storage is optional. */ }
    theme();
  };
  theme();

  // Each link opens one page. #voice and #setup open their first page.
  const links = [...document.querySelectorAll('#pages a')];
  const pages = links.filter(link => link.dataset.title);
  let view = '';
  function route() {
    const key = location.hash.slice(1);
    const link = pages.find(a => a.hash === '#' + key) || pages.find(a => key && a.hash.startsWith('#' + key + '/')) || pages[0];
    view = link.hash.slice(1);
    for (const a of links) {
      if (a === link) a.setAttribute('aria-current', 'page');
      else a.removeAttribute('aria-current');
      a.toggleAttribute('data-open', a.hash.slice(1) === view.split('/')[0]);
    }
    text('title', link.dataset.title);
    for (const page of document.querySelectorAll('[data-page]')) page.hidden = page.dataset.page !== view;
    for (const badge of document.querySelectorAll('[data-for]')) badge.hidden = badge.dataset.for !== view;
    showCallbar(state);
  }
  function go(hash) {
    if (location.hash !== hash) history.pushState(null, '', hash);
    route();
    if (el('page-title').getBoundingClientRect().top < 0) el('page-title').scrollIntoView();
  }
  function showCallbar(s) {
    const typed = !!s?.typed_job?.running && s.typed_job.speak;
    // Those pages have their own Stop button next to what is playing.
    el('callbar').hidden = !s?.active || view === 'voice/talk' || typed && view === (s.typed_job.sample ? 'setup/provider' : 'voice/ask');
    text('callbar-text', s?.ending ? 'Stopping…' : typed ? (s.typed_job.sample ? 'Playing a voice sample.' : 'Lapis is answering your question.') : 'Call in progress.');
    el('callbar-stop').disabled = !!s?.ending;
  }
  document.addEventListener('click', event => {
    const link = event.target.closest('a[href^="#"]');
    if (!link || event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    go(link.hash);
  });
  window.addEventListener('hashchange', route);
  window.addEventListener('popstate', route);
  route();
  el('configure').onclick = () => { go('#setup/provider'); el(accountOf(state.provider) + '-settings').open = true; };

  function notice(message, failed = false) {
    clearTimeout(timer);
    text('feedback', message);
    el('feedback').classList.toggle('failed', failed);
    el('feedback').hidden = !message;
    timer = setTimeout(() => { el('feedback').hidden = true; }, failed ? 7000 : 3500);
  }
  const dialog = el('confirm');
  let answer;
  function closePrompt(accepted = false) {
    dialog.close();
    text('confirm-text', '');
    answer?.(accepted && !document.hidden);
    answer = null;
  }
  el('cancel').onclick = () => closePrompt();
  el('accept').onclick = () => closePrompt(true);
  dialog.oncancel = () => closePrompt();
  function ask(title, description, action, danger = false) {
    text('confirm-title', title);
    text('confirm-text', description);
    text('accept', action);
    el('accept').className = danger ? 'danger' : 'primary';
    dialog.showModal();
    return new Promise(resolve => { answer = resolve; });
  }
  el('done').onclick = () => el('reveal').close();
  el('reveal').onclose = () => text('new-code', '');
  function clearKeys() {
    for (const field of document.querySelectorAll('input[type=password]')) field.value = '';
  }
  function lock() {
    state = updated = null;
    control.reset();
    el('service-options').replaceChildren();
    for (const id of ['test-asked','test-reply','test-used','test-error']) text(id,'');
    text('task-services',''); text('service-count','Off'); text('service-check','');
    el('app').hidden = true;
    el('offline').hidden = true;
    el('login').hidden = false;
    for (const form of document.forms) form.reset();
    for (const key of Object.keys(accounts)) el(key+'-change').hidden=true;
    for (const section of document.querySelectorAll('details')) section.open = false;
    for (const id of ['status','error','new-code','login-error']) text(id, '');
    for (const id of ['task-list','done-list']) el(id).replaceChildren();
    closePrompt();
    el('reveal').close();
    notice('');
  }
  window.addEventListener('pagehide', () => { ++revision; lock(); });
  window.addEventListener('pageshow', event => { if (event.persisted) refresh(); });

  async function api(body) {
    let response;
    try {
      response = await fetch(body ? '/api/action' : '/api/state', {
        method: body ? 'POST' : 'GET', cache: 'no-store', credentials: 'same-origin',
        mode: 'same-origin', redirect: 'error', signal: AbortSignal.timeout(body ? 45000 : 12000),
        headers: body ? {'Content-Type': 'application/json', 'X-Lapis-Voice': '1', ...control.headers()} : {},
        body: body ? JSON.stringify(body) : undefined,
      });
    } catch { throw new Error('Couldn’t reach Lapis. Check the connection.'); }
    const data = await response.json().catch(() => null);
    if (!response.ok || !data || (body && data.ok !== true)) {
      const error = new Error(data?.error || 'Couldn’t complete that request. Try again.');
      error.unauthorized = response.status === 401;
      error.conflict = response.status === 409;
      throw error;
    }
    return data;
  }

  function count(id) {
    const input = el(id);
    text(id + '-count', input.value.length + ' / ' + input.maxLength);
  }
  for (const id of ['request','notes']) el(id).oninput = () => count(id);
  function describeEleven(s) {
    const saved = !!s?.elevenlabs, fresh = saved ? el('new-agent').checked : !value('agent');
    el('eleven-saved').hidden = el('new-agent-row').hidden = el('eleven-hint').hidden = !saved;
    el('eleven-key').required = !saved;
    el('agent').disabled = saved && fresh;
    el('agent').placeholder = saved ? 'Saved · ends in ' + s.eleven_agent : '';
    text('agent-help', saved ? (fresh ? 'A new agent starts without your current agent’s tools. The old one stays in ElevenLabs.' : 'Leave blank to keep the saved agent.') : 'Leave blank to create a new private agent.');
    text('voice-help', fresh ? 'Leave blank for the default voice.' : 'Leave blank to keep the agent’s voice. A new voice applies everywhere you use this agent.');
  }
  el('agent').oninput = el('new-agent').onchange = () => describeEleven(state);
  const callProvider = el('call-provider');
  function describeProvider(s) {
    const key=callProvider.value, connected=s[key], selected=s.provider===key;
    const features=key!=='elevenlabs' ? (key==='duplex'?'Listens while it talks':key==='gemini'?'Takes turns':'OpenAI voice')+' · Web search '+(toolsOf(s,key).search?'on':'off')+' · Spoken drafts '+(toolsOf(s,key).drafts?'on':'off') : 'Your ElevenLabs agent supplies the voice and tools. Web search: ' + (s.agent_tools?.exa ? 'Exa.' : 'not confirmed. Check it under ElevenLabs.');
    text('call-features', !connected ? 'Not connected. Add this provider below.' : features);
    text('apply-provider',!connected?'Set up '+providers[key]:selected?'Selected for calls':s.active?'End the call to switch':'Use '+providers[key]);
    el('apply-provider').disabled=!!connected && (selected || s.active);
  }
  function renderAgent(s) {
    const found=s.agent_tools;
    el('search-status').hidden=!s.elevenlabs;
    text('exa-state',!found?'Not checked yet. Check whether your agent can use Exa.':(found.exa?'Exa is added to your agent.':'Exa isn’t added to your agent. Connecting it in ElevenLabs isn’t enough; add its tool to the agent too.')+' Checked '+new Date(found.at*1000).toLocaleString()+'.');
  }
  const testWith = el('test-provider');
  let dismissed = 0;
  function renderTest(s) {
    if (!s) return;
    el('ask-setup').hidden=s.elevenlabs || s.openai || s.gemini;
    for (const option of testWith.options) {
      option.disabled=!s[option.value];
      option.textContent=plain(option.value)+(option.value==='duplex'?' · Beta':'')+(s[option.value]?'':' · Not connected');
    }
    if (!state || state.provider!==s.provider || !s[testWith.value]) testWith.value=s[s.provider]?s.provider:Object.keys(providers).find(k=>s[k]) || 'elevenlabs';
    const key=testWith.value, test=s.typed_tests?.[key];
    const job=s.typed_job, running=!!job?.running, speak=el('test-speak');
    if (!el('test-ask').hasAttribute('aria-busy')) {
      text('test-ask',running ? (job.sample?'Playing a voice sample…':job.speak?'Lapis is answering…':'Waiting for the answer…') : speak.checked && s.visible?'Ask and play':'Ask');
      el('test-ask').disabled=running || s.active || !s[key];
    }
    const asking=running && !job.sample, over=job && !running && !job.sample && job.provider===key && dismissed!==job.id;
    el('test-stop').hidden=!asking;
    if (!el('test-stop').hasAttribute('aria-busy')) {
      el('test-stop').disabled=!!job?.stopping;
      text('test-stop',job?.stopping?'Stopping…':'Stop');
    }
    speak.disabled=!s.visible;
    text('speak-help',!s.visible?'Open Lapis Voice on the device to hear answers. You can still get a written one.':speak.checked?'Speaks through your Lapis with the face moving. The microphone isn’t used.':'The answer appears here only.');
    text('test-error',over ? job.error : '');
    text('test-note',over ? job.note : '');
    text('test-cost',(key!=='elevenlabs' ? 'Billed as '+plain(key)+(key==='gemini'?' use':' time')+', plus web search if it’s used. Web search is '+(toolsOf(s,key).search?'on':'off')+' in Setup.' : 'Uses ElevenLabs credits, plus Exa credits if it searches.')+' Doesn’t change your call provider. Leave out private details.');
    el('test-result').hidden=!test;
    text('test-asked',test?'You asked: '+test.question:'');
    text('test-reply',test?test.reply:'');
    text('test-used',!test?'':test.stopped?'Stopped early. This answer may be incomplete.':test.checking?'Checking which tools were used…':!test.used?(accountOf(key)==='gemini'?'Google didn’t report a search for this answer.':'Couldn’t confirm which tools were used.'):!test.used.length?'No tools used. The answer came from the model alone.':'Tools used: '+test.used.map(t=>t.name+(t.ok?'':' (failed)')).join(', '));
    el('test-used').classList.toggle('good',!test?.stopped && !!test?.used?.length && test.used.every(t=>t.ok));
  }
  const voicePicker = {openai:'selection', gemini:'gemini-voice'};
  function renderSamples(s) {
    if (!s) return;
    const job=s.typed_job;
    for (const key of Object.keys(accounts)) {
      const play=el(key+'-play'), stop=el(key+'-stop'), mine=job?.sample && job.provider===key, playing=mine && job.running;
      const picked=voicePicker[key] && value(voicePicker[key]), saved=key==='openai'?s.voice:s.gemini_settings.voice;
      el(key+'-sample').hidden=!s[key];
      stop.hidden=!playing;
      if (!play.hasAttribute('aria-busy')) {
        play.disabled=!s.visible || s.active || !!job?.running;
        text(key+'-play',playing?'Playing…':picked && picked!==saved?'Play selected voice':'Play current voice');
      }
      if (!stop.hasAttribute('aria-busy')) {
        stop.disabled=!!job?.stopping;
        text(key+'-stop',job?.stopping?'Stopping…':'Stop');
      }
      const failed=mine && !job.running && job.error;
      el(key+'-sample-note').classList.toggle('problem',!!failed);
      text(key+'-sample-note',failed || (!s.visible?'Open Lapis Voice on the device to hear a sample.':s.active && !playing?'You can play a sample when Lapis is free.':
        key==='elevenlabs'?'Plays your saved agent’s greeting on Lapis. Save a new voice first to hear it. Uses a few credits.':'Plays a short line on Lapis, even before you save. Billed as a few seconds of '+plain(key==='openai'?'openai':'gemini')+'.'));
    }
  }
  for (const key of Object.keys(accounts)) {
    el(key+'-play').onclick=()=>act(el(key+'-play'),'sample',{provider:key,voice:voicePicker[key]?value(voicePicker[key]):''});
    el(key+'-stop').onclick=()=>act(el(key+'-stop'),'stop_answer');
    if (voicePicker[key]) el(voicePicker[key]).addEventListener('change',()=>renderSamples(state));
  }
  el('test-stop').onclick=()=>act(el('test-stop'),'stop_answer');
  el('check-tools').onclick=()=>act(el('check-tools'),'agent_tools');
  testWith.onchange=el('test-speak').onchange=()=>renderTest(state);
  el('test-question').onkeydown=event=>{
    if (event.key!=='Enter' || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    if (!el('test-ask').disabled) el('agent-test').requestSubmit();
  };
  callProvider.onchange=()=>describeProvider(state);
  el('change-provider').onclick=()=>{go('#setup/provider');callProvider.focus({preventScroll:true});};
  el('apply-provider').onclick=()=>{
    const key=callProvider.value;
    if (!state[key]) { const panel=el(accountOf(key)+'-settings');panel.open=true;panel.scrollIntoView();return; }
    switchProvider(el('apply-provider'),key);
  };
  function switchProvider(button,key) {
    act(button, 'provider', {provider:key}, ['Use ' + providers[key] + '?', (key==='duplex' ? 'Duplex 1 listens the whole time a call is open, even while it talks. It can pick up other people nearby, so tell them. ' : '') + 'Future calls will use this provider. Wake listening will pause.' + (state.memory_enabled ? ' Your notes will be shared with this provider on calls.' : '') + (state.selected_services?.length ? ' Selected connector names will also be shared.' : ''), 'Switch provider']);
  }
  async function copy(button, words) {
    let ok = true;
    try { await navigator.clipboard.writeText(words); }
    catch {
      // Some in-app browsers block the clipboard API but allow this older way.
      const box = document.createElement('textarea');
      box.value = words; box.style.position = 'fixed'; box.style.opacity = '0';
      document.body.append(box); box.select();
      try { ok = document.execCommand('copy'); } catch { ok = false; }
      box.remove(); button.focus();
    }
    if (!ok) return notice('Couldn’t copy. Select the text and copy it yourself.', true);
    button.classList.add('copied');
    setTimeout(() => button.classList.remove('copied'), 1500);
    notice('Copied. Paste it into a chat.');
  }
  function taskRow(task, s) {
    const row = el('task-row').content.firstElementChild.cloneNode(true);
    const find = q => row.querySelector(q), short = task.request.slice(0, 60);
    const box = find('input'), send = find('.task-send'), remove = find('.task-delete'), copier = find('.copy');
    row.classList.toggle('done', task.done);
    find('.task-text').textContent = task.request;
    find('.meta').textContent = 'Saved ' + new Date(task.created*1000).toLocaleString(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'})
      + ' · ' + ({sent:'Sent to chat', unknown:'Delivery not confirmed. Check the chat.'}[task.sent] || 'Not sent');
    box.checked = task.done;
    box.setAttribute('aria-label', 'Completed: ' + short);
    copier.setAttribute('aria-label', 'Copy task: ' + short);
    remove.setAttribute('aria-label', 'Delete task: ' + short);
    send.hidden = task.done || !!task.sent;
    send.disabled = !s.bridge;
    box.onchange = async () => {
      await act(box, 'task_done', {id:task.id, done:box.checked});
      if (!state) return;
      renderTasks(state, true); control.render(state.control);  // Also puts the tick back if saving failed.
      const moved = state.tasks.find(t => t.id === task.id)?.done;
      (moved && !el('done-tasks').open ? el('done-tasks').querySelector('summary') : [...document.querySelectorAll('.tasks li')].find(li => li.dataset.id === task.id)?.querySelector('input'))?.focus({preventScroll:true});
    };
    copier.onclick = () => copy(copier, task.request);
    send.onclick = () => act(send, 'send', {id:task.id}, ['Send to Lapis chat for review?', task.request + '\n\nYou still need to confirm in chat.', 'Send for review']);
    remove.onclick = () => act(remove, 'dismiss', {id:task.id}, ['Delete this task?', task.request, 'Delete', true]);
    row.dataset.id = task.id;
    return row;
  }
  function renderTasks(s, force = false) {
    if (!force && state && state.bridge === s.bridge && JSON.stringify(state.tasks) === JSON.stringify(s.tasks)) return;
    const open = s.tasks.filter(t => !t.done), done = s.tasks.filter(t => t.done);
    el('task-list').replaceChildren(...open.map(t => taskRow(t, s)));
    el('done-list').replaceChildren(...done.map(t => taskRow(t, s)));
    el('done-tasks').hidden = !done.length;
    text('done-count', done.length);
    if (!state) el('compose').open = !open.length;
  }
  const effect = el('light-mode'), color = el('light-color'), level = el('light-level');
  const lightValues = () => ({mode:effect.value, color:color.value, brightness:level.value});
  function showLight(s) {
    el('light-options').hidden = effect.value === 'off';
    text('light-percent', level.value + '%');
    level.setAttribute('aria-valuetext',level.value + ' percent');
    text('light-explain', ({off:'', speech:'Brightness follows the volume of the spoken reply, not the microphone.', breathe:'The light slowly brightens and dims.', steady:'The light stays at the brightness you choose.'})[effect.value]);
    const report=s?.light_report || {}, stage=report.preview;
    const running=['starting','playing','finishing'].includes(stage);
    const ready = s && s.light_ready && s.visible && !s.active;
    el('preview-light').disabled = !ready || running;
    text('preview-light',running ? (stage==='playing'?'Previewing…':'Checking strip…') : 'Preview on device');
    text('light-help', ready ? 'Try it for three seconds without a call or saving changes.' : s?.active ? 'End the call before previewing.' : 'Keep Lapis Voice visible and uncovered on Lapis to preview.');
    const info={starting:'Waiting for the light strip…',playing:'Lapis accepted the light preview.',finishing:'Restoring system lighting…',complete:'Preview finished. Lapis accepted the light and returned control to the system.',interrupted:'Preview interrupted. Bring Lapis Voice to the front and try again.'};
    text('light-result',s?.light_error ? '' : report.output && s?.active ? 'Lapis is displaying the reply light.' : info[stage] || '');
  }
  effect.onchange = level.oninput = () => showLight(state);
  el('light').onsubmit = event => { event.preventDefault(); act(el('save-light'), 'light', lightValues()); };
  el('preview-light').onclick = () => act(el('preview-light'), 'preview_light', lightValues());
  const selectedNames = keys => keys.map(k => state.services[k].label).join(', ');
  function renderServices(s) {
    if (!s.services) return;
    const selected = s.selected_services;
    text('service-count', selected.length ? selected.length + ' selected' : 'Off');
    el('task-services').hidden = !selected.length;
    text('task-services', selected.length ? 'Selected for planning: ' + selected.map(k => s.services[k].label).join(', ') + '. Account access still requires chat approval.' : '');
    const list = el('service-options');
    if (!state || JSON.stringify(state.services) !== JSON.stringify(s.services) || JSON.stringify(state.selected_services) !== JSON.stringify(selected)) {
      list.replaceChildren(...Object.entries(s.services).map(([key, item]) => {
        const label = document.createElement('label'); label.className = 'check';
        const box = document.createElement('input'); box.type = 'checkbox'; box.value = key;
        box.disabled = item.state !== 'connected'; box.checked = !box.disabled && selected.includes(key);
        const name = document.createElement('span'); name.textContent = item.label;
        const hint = document.createElement('span'); hint.className = 'meta';
        const status = {connected:'Connected',disconnected:'Not connected',stale:'Check again',unknown:'Not verified'}[item.state];
        hint.textContent = status + (item.at ? ' · ' + (key === 'notion' ? 'Chat checked ' : 'Checked ') + new Date(item.at*1000).toLocaleString(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'}) : '');
        name.append(hint); label.append(box,name); return label;
      }));
    }
    text('service-check', !s.bridge ? 'Review bridge offline. Reconnect it in Lapis chat.' : Object.values(s.services).some(item => item.state === 'connected') ? '' : 'No verified services. Refresh connections or connect one in Lapis Settings.');
    el('check-services').disabled = !s.bridge;
  }
  el('check-services').onclick = () => act(el('check-services'),'check_services');
  el('clear-services').onclick = () => act(el('clear-services'),'services',{services:''});
  el('service-form').onsubmit = event => {
    event.preventDefault();
    const keys = [...el('service-options').querySelectorAll('input:checked:not(:disabled)')].map(box => box.value);
    const prompt = keys.length ? ['Share these service names?',selectedNames(keys) + '. Future calls will include these names with the selected provider, even if you switch providers. No account contents are shared.', 'Save selection'] : null;
    act(el('save-services'),'services',{services:keys.join(',')},prompt);
  };
  function security(s) {
    const sec = s.security;
    const date = t => new Date(t * 1000).toLocaleString();
    text('security-state', !sec.protected ? 'Check storage' : sec.excluded === false ? 'Check backups' : 'Encrypted');
    el('security-state').classList.toggle('good',sec.protected && sec.excluded !== false);
    text('vault-status',sec.protected ? 'Encrypted · Linux systemd' : 'Check file permissions or old credentials');
    text('sync-status',sec.excluded ? 'Voice folder excluded' : sec.excluded === false ? 'Exclusion not verified' : 'Not installed');
    text('browser-status',s.control.label + (s.control.active ? ' · In control' : ' · Watching'));
    for (const k of Object.keys(accounts)) {
      const p=sec[k];
      el(k+'-security').hidden=!p;
      if (!p) { el(k+'-change').hidden=true;el(k+'-candidate').value='';continue; }
      text(k+'-updated',p.key_updated ? 'Key updated '+date(p.key_updated) : p.imported_at ? 'Original key date unknown · Previous file saved '+date(p.imported_at) : 'Original key date unknown');
      text(k+'-tested',p.live_checked_at ? 'Model and Live connection verified '+date(p.live_checked_at) : p.tested_at ? (k==='openai'?'Model read only · ':'Read access verified ')+date(p.tested_at) : 'Not tested in Security');
    }
  }
  function render(s) {
    if (state?.control.active && !s.control.active) { closePrompt(); clearKeys(); }
    if (state && !state.control.active && s.control.active) {
      el('notes').value=s.memory;el('share').checked=s.memory_enabled;
      el('selection').value=s.voice;el('search').checked=s.search;el('live-drafts').checked=s.drafts;
      el('gemini-voice').value=s.gemini_settings.voice;el('gemini-search').checked=s.gemini_settings.search;el('gemini-drafts').checked=s.gemini_settings.drafts;
    }
    renderServices(s);
    security(s);
    if (!state || state.provider!==s.provider || !s.control.active) callProvider.value=s.provider;
    describeProvider(s);
    renderAgent(s);
    renderTest(s);
    if (!state || s.quiet_seconds!==state.quiet_seconds || !s.control.active) el('quiet-seconds').value=String(s.quiet_seconds);
    text('quiet-state',s.quiet_seconds+' seconds');
    if (s.light) {
      if (!state || JSON.stringify(s.light) !== JSON.stringify(state.light)) {
        effect.value = s.light.mode; color.value = s.light.color; level.value = s.light.brightness;
      }
      text('light-state', [...effect.options].find(o => o.value === s.light.mode)?.textContent || 'Off');
      text('light-error',s.light_error || '');
      showLight(s);
    }
    const saved = s[s.provider];
    const provider = providers[s.provider];
    const paused = s.paused || !s.enabled;
    const typed = !!s.typed_job?.running && s.typed_job.speak;
    const sound = saved && !paused && !s.active ? s.sound : null;  // [what is wrong, how to fix it]
    text('provider-name', provider);
    text('phase', s.active ? (s.phase || 'In call') : !saved ? 'Not set up' : paused ? 'Paused' : sound ? 'Can’t listen' : s.visible ? 'Wake on' : 'Away');
    el('phase').classList.toggle('ready', !!saved && s.visible && !sound && (!paused || s.active));
    text('state', !saved ? 'Connect a voice provider' : !s.visible ? 'Open Lapis Voice on the device' : s.active ? (typed ? (s.typed_job.sample ? 'Playing a voice sample' : 'Answering your typed question') : 'Call in progress') : paused ? 'Wake listening is paused' : sound ? sound[0] : 'Say “Hey Lapis”');
    text('status', s.ending ? 'Stopping…' : typed ? 'Playing on Lapis' : sound ? '' : s.status);
    text('sound', sound ? '“Hey Lapis” won’t work until you fix this. ' + sound[1] : '');
    text('error', s.error);
    el('configure').hidden = saved;
    el('controls').hidden = !saved;
    el('talk').hidden = s.active;
    el('talk').disabled = !s.visible;
    el('stop').hidden = !s.active;
    el('stop').disabled = !!s.ending;
    text('stop',s.ending?'Stopping…':typed?(s.typed_job.sample?'Stop sample':'Stop answer'):'End call');
    text('wake', paused ? 'Resume wake' : 'Pause');
    text('cloud', (saved && paused ? '“Hey Lapis” won’t work on the device until you tap Resume wake, or swipe up on its sensor and press. Talk now still starts one call. ' : '') + 'Wake listening uses the Lapis microphone locally while the face is visible. Calls send audio to ' + provider + ' and use account credits.');
    if (!state || JSON.stringify(state.poses) !== JSON.stringify(s.poses)) {
      window.VoiceFaces?.mount(el('looks'),(look,button)=>look==='doze' ? act(button,'doze') : act(button,'look',{look}));
    }
    for (const key of Object.keys(accounts)) {
      text(key + '-label', s[key] ? (key === accountOf(s.provider) ? 'Selected' + (key === 'gemini' ? ' · ' + (s.provider === 'duplex' ? 'Duplex 1' : 'Live 1') : '') : 'Saved') : '');
      el(key + '-options').hidden = !s[key];
    }
    for (const key of Object.keys(providers)) el(key + '-use').hidden = key === s.provider;
    for (const item of el('looks').querySelectorAll('button')) item.disabled = !s.visible || s.active;
    el('tuning').hidden = !s.elevenlabs;
    describeEleven(s);
    for (const [id, saved] of [['eleven-key',s.elevenlabs],['openai-key',s.openai],['gemini-key',s.gemini]]) el(id).placeholder = saved ? 'Saved' : '';
    el('openai-key').required = !s.openai;
    el('key-hint').hidden = !s.openai;
    if (!state || JSON.stringify(state.voices) !== JSON.stringify(s.voices)) {
      el('selection').replaceChildren(...s.voices.map(voice => new Option(voice,voice)));
    }
    const g = s.gemini_settings, was = state?.gemini_settings;
    el('gemini-key').required = !s.gemini;
    el('gemini-hint').hidden = !s.gemini;
    if (!state || JSON.stringify(g.added) !== JSON.stringify(was.added)) {
      const group = (title, rows) => {
        const box = document.createElement('optgroup'); box.label = title;
        box.append(...rows.map(([id, name, language]) => new Option(language === 'en-US' ? name : name + ' · ' + language, id))); return box;
      };
      el('gemini-voice').replaceChildren(...(g.added.length ? [group('Your voices', g.added)] : []), group('Google voices', g.voices));
      el('gemini-voice').value = g.voice;
    }
    if (!state || !s.control.active || el('gemini-voice').value === was.voice || g.voice !== was.voice) el('gemini-voice').value = g.voice;
    el('more-voices').hidden = !s.gemini;
    for (const name of ['search','drafts']) if (!state || !s.control.active || el('gemini-'+name).checked === was[name]) el('gemini-'+name).checked = g[name];
    if (!state || !s.control.active || el('selection').value === state.voice || !el('selection').value) el('selection').value = s.voice;
    if (!state || !s.control.active || el('search').checked === state.search) el('search').checked = s.search;
    if (!state || !s.control.active || el('live-drafts').checked === state.drafts) el('live-drafts').checked = s.drafts;
    if (!state || !s.control.active || el('notes').value === state.memory) el('notes').value = s.memory;
    if (!state || !s.control.active || el('share').checked === state.memory_enabled) el('share').checked = s.memory_enabled;
    const unused = !!s.memory && !s.memory_enabled;
    text('share-help', (unused ? 'Your notes are saved but not in use. Tick the box and save to use them. ' : '') + 'When on, your notes are sent to whichever provider answers, in calls and typed questions. Lapis doesn’t save new memories by itself.');
    const memoryLink = document.createElement('a');
    memoryLink.href = '#memory'; memoryLink.textContent = 'Open Memory';
    el('test-memory').replaceChildren(!s.memory ? 'Memory: no notes saved. ' : unused ? 'Memory: off, so your saved notes aren’t used. ' : 'Memory: on. Your saved notes are sent with the question. ', memoryLink);
    text('bridge', s.bridge ? '' : 'Chat is unavailable, so sending is off. You can still copy a task and paste it into chat.');
    renderTasks(s);
    count('notes'); count('request');
    el('login').hidden = true;
    el('app').hidden = false;
    el('refresh').querySelector('span').textContent = 'Updated ' + new Date().toLocaleTimeString();
    el('refresh').title = 'Refresh voice status';
    el('refresh').setAttribute('aria-label', 'Refresh voice status. ' + el('refresh').textContent);
    renderSamples(s);
    showCallbar(s);
    control.render(s.control);
    state = s;
    clearTimeout(jobTimer);
    if (s.typed_job?.running) jobTimer = setTimeout(() => { if (state && !saving && !document.hidden) refresh(); }, 1000);
  }
  async function refresh() {
    if ((reading && !saving) || document.hidden) return;
    const current = revision;
    reading = true;
    try {
      const data = await api({action:'poll'});
      if (current !== revision) return;
      if (!Object.hasOwn(providers,data.provider) || !Array.isArray(data.voices) || !Array.isArray(data.gemini_settings?.voices) || !Array.isArray(data.poses)) throw new Error('Couldn’t read voice settings.');
      render(data);
      updated = new Date();
      el('offline').hidden = true;
    } catch (error) {
      if (current !== revision) return;
      if (error.unauthorized) { lock(); return; }
      el('offline').querySelector('span').textContent = error.message + (updated ? ' Showing old data from ' + updated.toLocaleTimeString() + '.' : '');
      el('offline').hidden = false;
    } finally {
      reading = false;
      el('loading').hidden = true;
    }
  }
  function busy(button, action) {
    const original = [...button.childNodes];
    const labels = {login:'Signing in', logout:'Signing out', send:'Sending', stop:'Stopping', stop_answer:'Stopping', sample:'Starting', pause:'Pausing', resume:'Resuming', talk:'Connecting', takeover:'Switching', check_services:'Checking', agent_tools:'Checking', add_voice:'Checking', agent_test:'Asking', test_key:'Testing', replace_key:'Checking key', preview_light:'Checking strip', look:'Previewing', doze:'Previewing', provider:'Switching', forget:'Removing', dismiss:'Deleting', tasks_clear:'Deleting'};
    const dots=document.createElement('span');dots.className='wait-dots';dots.setAttribute('aria-hidden','true');
    for (let i=0;i<3;i++) dots.append(document.createElement('i'));
    button.setAttribute('aria-busy','true');button.disabled=true;
    if (button.matches('input')) return () => { button.removeAttribute('aria-busy'); button.disabled=false; };
    if (!button.closest('#looks')) button.replaceChildren(labels[action] || 'Saving',dots);
    else button.append(dots);
    return () => {
      button.removeAttribute('aria-busy');
      button.replaceChildren(...original);
      button.disabled=false;
    };
  }
  async function act(button, action, payload = {}, confirmation) {
    if (saving || document.hidden) return;
    if (!control.allowed(action)) return notice('Take control in this tab to make changes.',true);
    saving = true;
    const form = button.form;
    let restore;
    try {
      if (confirmation && !(await ask(...confirmation))) return;
      const current = ++revision;
      restore=busy(button,action);
      text('login-error', '');
      const result = await api({action, ...payload});
      restore();restore=null;
      if (current !== revision) return;
      if (!['sample','stop_answer'].includes(action)) clearKeys();
      if (action === 'logout') { lock(); return; }
      if (action === 'rotate') {
        text('new-code', result.code);
        el('reveal').showModal();
      } else notice(result.message || 'Saved.');
      if (action === 'replace_key') form.hidden = true;
      if (action === 'draft' || action === 'eleven') form.reset();
      if (action === 'draft') el('compose').open = false;
      if (action === 'services' && !payload.services) {
        for (const box of el('service-options').querySelectorAll('input')) box.checked = false;
      }
      if (action === 'login') { el('login').hidden = true; el('loading').hidden = false; }
      if (action === 'openai') { el('selection').value = payload.voice; el('search').checked = payload.search; }
      await refresh();
      if (action==='preview_light' || action==='stop' || action==='pause' || action==='resume') {
        const delay=action==='preview_light'?3400:900;
        setTimeout(()=>{if (state && !saving && current===revision && !document.hidden) refresh();},delay);
      }
    } catch (error) {
      restore?.();restore=null;
      if (error.unauthorized && action !== 'login') lock();
      if (error.conflict) await refresh();
      if (action === 'login') { text('login-error', error.message); el('code').select(); }
      else notice(error.message, true);
    } finally {
      restore?.();
      saving = false;
    }
  }
  function submit(id, callback) {
    el(id).onsubmit = event => { event.preventDefault(); callback(el(id).querySelector('button')); };
  }
  control.bind(act);
  submit('agent-test', button=>{
    dismissed=state?.typed_job?.id || 0;
    act(button,'agent_test',{provider:testWith.value,text:value('test-question'),speak:el('test-speak').checked && !el('test-speak').disabled});
  });
  el('callbar-stop').onclick=()=>act(el('callbar-stop'),'stop');
  submit('quiet-form', button=>act(button,'quiet',{seconds:value('quiet-seconds')}));
  submit('login', button => act(button, 'login', {code: value('code')}));
  submit('rotate', button => act(button, 'rotate', {code: value('current')}, ['Change setup code?', 'Other sessions will be signed out.', 'Change code']));
  for (const action of ['talk','stop','logout']) el(action).onclick = () => act(el(action), action);
  el('wake').onclick = () => act(el('wake'), state.paused || !state.enabled ? 'resume' : 'pause');
  for (const key of Object.keys(providers)) el(key + '-use').onclick = () => switchProvider(el(key + '-use'), key);
  for (const [key, name] of Object.entries(accounts)) {
    const forget = el(key + '-forget');
    const change = el(key+'-change'), input = el(key+'-candidate');
    el(key+'-replace').onclick=()=>{
      change.hidden=!change.hidden;input.value='';
      if (!change.hidden) input.focus();
    };
    el(key+'-test').onclick=()=>act(el(key+'-test'),'test_key',{provider:key},['Test '+name+'?', key==='openai' ? 'Check model access and connect to OpenAI Live without starting a voice session or sending audio.' : 'Check read access using your saved key. No voice call, audio or messages will be sent.', 'Run test']);
    submit(key+'-change',button=>act(button,'replace_key',{provider:key,key:input.value.trim()},['Replace the '+name+' key?', 'Check the new key first. This keeps your provider settings and does not revoke your previous key at the provider.', 'Test and replace']));
    forget.onclick = () => act(forget, 'forget', {provider:key}, ['Remove ' + name + ' key?', (key === 'gemini' ? 'This removes both Gemini models. ' : '') + 'This removes local access. It does not delete your cloud account or agents.', 'Remove key', true]);
  }
  el('tune').onclick = () => act(el('tune'), 'tune', {}, ['Turn off cloud silence timeout?', 'Use a dedicated ElevenLabs agent only. This sets its silence limit to −1 (off) for all callers, keeping its voice. Requires write permission. Lapis still applies your local silence limit, 110 seconds for a reply and 5 minutes per call.', 'Update agent']);
  submit('eleven', button => {
    const saved = state.elevenlabs, fresh = saved ? el('new-agent').checked : !value('agent');
    const agent = fresh ? '' : value('agent'), voice = value('voice-id'), key = value('eleven-key');
    if (saved && !fresh && !agent && !voice && !key) return notice('Nothing to change. Enter a new agent ID, voice ID or key.', true);
    const title = fresh ? 'Create a new agent?' : agent ? 'Use this agent?' : voice ? 'Change this agent’s voice?' : 'Replace the ElevenLabs key?';
    const detail = [fresh ? 'This makes a new private agent in your ElevenLabs account.' : '', voice && !fresh ? 'The voice changes everywhere you use this agent.' : '',
      key ? 'The key is checked before it’s saved.' : 'Your saved key is used.', saved ? '' : 'Calls use credits and include memory if enabled.'].filter(Boolean).join(' ');
    act(button, 'eleven', {key, agent, voice_id:voice, new_agent:saved && fresh}, [title, detail, fresh ? 'Create agent' : 'Save']);
  });
  submit('openai', button => act(button, 'openai', {key:value('openai-key'), voice:value('selection'), search:el('search').checked, drafts:el('live-drafts').checked}, ['Save OpenAI Live preview?', 'New keys are checked for model read access and a Live connection. Calls use OpenAI credits and include memory if enabled.', 'Save OpenAI']));
  el('gemini-add').onclick = async () => {
    if (!value('gemini-other')) return notice('Type a Google voice name first.', true);
    await act(el('gemini-add'), 'add_voice', {text:value('gemini-other')});
    if (state?.gemini_settings.added.some(v => [v[0], v[1].toLowerCase()].includes(value('gemini-other').toLowerCase()))) el('gemini-other').value = '';
  };
  el('gemini-other').onkeydown = event => { if (event.key === 'Enter') { event.preventDefault(); el('gemini-add').click(); } };
  submit('gemini', button => act(button, 'gemini', {key:value('gemini-key'), voice:value('gemini-voice'), search:el('gemini-search').checked, drafts:el('gemini-drafts').checked}, ['Save Gemini?', 'A new key is checked for access to both models without starting a call. Calls use your Google account and include memory if enabled.', 'Save Gemini']));
  submit('memory', button => {
    const notes = el('notes').value;
    act(button, 'memory', {text:notes, enabled:el('share').checked}, !notes.trim() && state.memory ? ['Clear voice memory?', 'Remove all private notes from this Lapis?', 'Clear memory', true] : null);
  });
  submit('task', button => {
    if (!value('request')) return notice('Write a task first.', true);
    act(button, 'draft', {text:value('request')});
  });
  el('clear-done').onclick = () => act(el('clear-done'), 'tasks_clear', {}, ['Delete completed tasks?', 'This removes them from Lapis. It can’t be undone.', 'Delete completed', true]);
  el('refresh').onclick = el('retry').onclick = () => { if (!saving) refresh(); };
  document.addEventListener('visibilitychange', () => {
    // Keep a typed key while someone copies an ID from another tab, but not for long.
    if (document.hidden) { closePrompt(); leftAt = Date.now(); keyTimer = setTimeout(clearKeys, 300000); return; }
    clearTimeout(keyTimer);
    if (Date.now() - leftAt > 300000) clearKeys();
    if (!saving && el('login').hidden) refresh();
  });
  setInterval(() => { if (state && !saving && el('offline').hidden && !el('reveal').open) refresh(); }, 6000);
  refresh();
});
