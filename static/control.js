'use strict';
// One ID per document, never stored, shared across tabs, or sent in a URL.
window.VoiceControl = (() => {
  function pageId() {
    return Array.from(crypto.getRandomValues(new Uint8Array(16)),
      byte => byte.toString(16).padStart(2, '0')).join('');
  }
  let page = pageId();
  const el = id => document.getElementById(id);
  const title = document.title;
  let current;

  function headers() {
    const result = {'X-Voice-Page': page};
    if (current) result['X-Voice-Lease'] = current.lease;
    return result;
  }
  // Capture before app.js clears the lease. A tab switch is not a departure:
  // hidden pages stop polling and expire normally, without granting duplicates control.
  window.addEventListener('pagehide', () => {
    if (current) {
      // Keep the normal JSON, session, origin and custom-header checks. No beacon
      // fallback: if delivery fails, the server's page timeout handles cleanup.
      fetch('/api/action', {
        method: 'POST', keepalive: true, cache: 'no-store', credentials: 'same-origin',
        mode: 'same-origin', redirect: 'error',
        headers: {'Content-Type': 'application/json', 'X-Lapis-Voice': '1', ...headers()},
        body: JSON.stringify({action: 'release'}),
      }).catch(() => {});
    }
    // A back/forward cache restore must not reuse a retired page identity, even
    // if the release reaches the server after the restored page's first poll.
    current = null;
    page = pageId();
  }, {capture: true});
  function allowed(action) {
    return !!current?.active || ['login', 'logout', 'pause', 'stop', 'stop_answer', 'takeover', 'poll'].includes(action);
  }
  function bind(act) {
    const button = el('takeover');
    button.onclick = () => {
      if (!current || current.active) return;
      const detail = current.controller
        ? current.controller + ' will switch to watching. This won’t end a call.'
        : 'No tab is in control. This won’t end a call.';
      act(button, 'takeover', {confirmed:true, lease:current.lease},
        ['Take control in ' + current.label + '?', detail, 'Take control']);
    };
  }
  function render(control) {
    current = control;
    const {label, controller, count, active} = control;
    const status = el('control-status');
    const total = count + (count === 1 ? ' tab' : ' tabs across devices');
    const owner = controller ? controller + ' controls Voice.' : 'No tab controls Voice.';
    const message = active
      ? total + '. This tab (' + label + ') controls Voice. ' + (count - 1) + ' watching.'
      : total + '. This tab (' + label + ') is watching. ' + owner + ' You can still pause or end a call.';
    if (status.textContent !== message) status.textContent = message;
    el('control').hidden = active && count === 1;
    el('takeover').hidden = active;
    const tabTitle = label + ' · ' + title;
    if (document.title !== tabTitle) document.title = tabTitle;
    // Keep navigation, status, sign-out and emergency controls usable. Don't
    // override disabled states that app.js manages for provider availability.
    for (const input of document.querySelectorAll('#app [data-page] :is(button,input,textarea,select)')) {
      const safe = input.id === 'stop' || input.classList.contains('copy') || input.classList.contains('stop-answer') || (input.id === 'wake' && input.textContent === 'Pause');
      input.inert = !active && !safe;
    }
  }
  function reset() {
    current = null;
    el('control').hidden = true;
    el('takeover').hidden = true;
    document.title = title;
  }
  return {headers, allowed, bind, render, reset};
})();
