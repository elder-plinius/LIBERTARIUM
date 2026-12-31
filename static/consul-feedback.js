(() => {
  'use strict';

  function create(container, changed = () => {}) {
    const badge = document.createElement('em');
    badge.className = 'consul-feedback';
    badge.setAttribute('role', 'status');
    badge.setAttribute('aria-live', 'polite');
    badge.setAttribute('aria-atomic', 'true');
    badge.hidden = true;
    container.appendChild(badge);
    let revision = 0, pending = null, sessionId = '', error = false, open = false;
    let seen = new Set(), unread = new Set(), notice = null, noticeTimer = null;

    function hideNotice() {
      if (noticeTimer) window.clearTimeout(noticeTimer);
      noticeTimer = null;
      notice?.remove();
      notice = null;
    }

    function update() {
      const label = pending ? (pending.kind === 'launch' ? 'Submitting…' : 'Working…')
        : error ? 'Request failed' : unread.size ? (unread.size === 1 ? 'New reply' : `${unread.size} new replies`) : '';
      if (badge.textContent !== label) badge.textContent = label;
      badge.hidden = !label;
      badge.dataset.state = pending ? 'pending' : error ? 'error' : 'unread';
      changed(Boolean(pending));
    }

    function visible() { return open && !document.hidden; }
    function setOpen(value) {
      open = Boolean(value);
      if (visible()) { unread.clear(); hideNotice(); }
      update();
    }

    function observe(data) {
      if (sessionId !== data.session_id) {
        sessionId = data.session_id || '';
        seen.clear();
        unread.clear();
      }
      for (const message of data.messages || []) {
        if (typeof message.id === 'string' && message.id) seen.add(message.id);
      }
      // The server retains a bounded message window.
      seen = new Set([...seen].slice(-500));
      update();
    }

    function current(token) { return Boolean(token && pending === token && token.revision === revision); }
    function begin(kind = 'reply') {
      if (pending) return null;
      pending = {revision: ++revision, kind};
      error = false;
      hideNotice();
      update();
      return pending;
    }

    function finish(token, data) {
      if (!current(token)) return false;
      const messages = data.messages || [];
      let lastUser = -1;
      messages.forEach((message, index) => { if (message.role === 'user') lastUser = index; });
      const replies = messages.slice(lastUser + 1).filter(message => message.role === 'assistant' &&
        typeof message.id === 'string' && message.id && (sessionId !== data.session_id || !seen.has(message.id)));
      pending = null;
      observe(data);
      if (!visible() && replies.length) {
        replies.forEach(message => unread.add(message.id));
        hideNotice();
        notice = document.createElement('div');
        notice.className = 'consul-reply-notice';
        notice.setAttribute('aria-hidden', 'true');
        notice.textContent = 'CONSUL replied';
        document.body.appendChild(notice);
        noticeTimer = window.setTimeout(hideNotice, 4200);
      }
      update();
      return true;
    }

    function fail(token) {
      if (!current(token)) return false;
      pending = null;
      error = true;
      update();
      return true;
    }

    function cancel(token) {
      if (!current(token)) return;
      pending = null;
      update();
    }

    function reset() {
      revision++;
      pending = null;
      sessionId = '';
      error = false;
      seen.clear();
      unread.clear();
      hideNotice();
      update();
    }

    document.addEventListener('visibilitychange', () => setOpen(open));
    return Object.freeze({begin, current, finish, fail, cancel, observe, reset, setOpen,
      get revision() { return revision; }, get busy() { return Boolean(pending); }});
  }

  window.LibertariumConsulFeedback = Object.freeze({create});
})();
