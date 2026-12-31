(() => {
  'use strict';

  const KEY = 'libertarium.consulWindow';
  const clamp = (value, min, max) => Math.max(min, Math.min(value, max));

  function attach({root, bar, panel, onDock}) {
    let open = false, preferred = null, gesture = null, mobileHeight = null;
    let suppressClick = false;
    try {
      const saved = JSON.parse(localStorage.getItem(KEY));
      if (saved && ['x', 'y', 'width', 'height'].every(key => Number.isFinite(saved[key])) && saved.width > 0 && saved.height > 0) preferred = saved;
    } catch (_) {}

    root.classList.add('consul-window');
    bar.classList.add('consul-window-bar');
    panel.classList.add('consul-window-panel');
    const button = (text, label, className) => {
      const node = document.createElement('button');
      node.type = 'button';
      node.textContent = text;
      node.setAttribute('aria-label', label);
      node.title = label;
      node.className = className;
      return node;
    };
    const move = button('⠿', 'Move CONSUL (drag or arrow keys); click for layout controls', 'consul-window-move');
    const resize = button('◢', 'Resize CONSUL (drag or arrow keys); click for layout controls', 'consul-window-resize');
    const controls = document.createElement('div');
    controls.className = 'consul-window-controls';
    controls.id = `${root.id}-layout`;
    controls.setAttribute('role', 'group');
    controls.setAttribute('aria-label', 'CONSUL layout');
    controls.hidden = true;
    for (const handle of [move, resize]) {
      handle.setAttribute('aria-controls', controls.id);
      handle.setAttribute('aria-expanded', 'false');
    }
    bar.prepend(move);
    root.append(controls, resize);
    const status = document.createElement('p');
    status.className = 'consul-window-status';
    status.setAttribute('role', 'status');

    function zoom() {
      if (root.currentCSSZoom > 0) return root.currentCSSZoom;
      let scale = 1;
      for (let node = root; node; node = node.parentElement) {
        const value = getComputedStyle(node).zoom;
        const factor = parseFloat(value) / (value.endsWith('%') ? 100 : 1);
        if (factor > 0) scale *= factor;
      }
      return scale;
    }

    function viewport() {
      const scale = zoom(), view = window.visualViewport;
      return {x: (view?.offsetLeft || 0) / scale, y: (view?.offsetTop || 0) / scale,
        width: (view?.width || window.innerWidth) / scale, height: (view?.height || window.innerHeight) / scale};
    }

    function rect() {
      const box = root.getBoundingClientRect(), scale = zoom();
      return {x: box.left / scale, y: box.top / scale, width: box.width / scale, height: box.height / scale};
    }

    function clearGeometry() {
      root.classList.remove('consul-window-sized');
      for (const key of ['left', 'top', 'right', 'bottom', 'width', 'height', 'maxHeight', 'transform']) root.style[key] = '';
    }

    function fit(box) {
      const view = viewport(), margin = 6, narrow = view.width < 580;
      const availableWidth = Math.max(1, view.width - margin * 2);
      const availableHeight = Math.max(1, view.height - margin * 2);
      const width = narrow ? availableWidth : clamp(box.width, Math.min(360, availableWidth), availableWidth);
      const height = clamp(narrow ? (mobileHeight || box.height) : box.height, Math.min(280, availableHeight), availableHeight);
      return {x: narrow ? view.x + margin : clamp(box.x, view.x + margin, view.x + view.width - width - margin),
        y: narrow ? view.y + view.height - height - margin : clamp(box.y, view.y + margin, view.y + view.height - height - margin), width, height};
    }

    function paint(box) {
      const fitted = fit(box);
      root.classList.add('consul-window-sized');
      Object.assign(root.style, {left: `${fitted.x}px`, top: `${fitted.y}px`, width: `${fitted.width}px`, height: `${fitted.height}px`,
        right: 'auto', bottom: 'auto', maxHeight: 'none', transform: 'none'});
      root.classList.toggle('consul-window-compact', fitted.width < 650);
      const narrow = viewport().width < 580;
      controls.querySelectorAll('[data-desktop-layout]').forEach(node => { node.disabled = narrow; });
      move.style.cursor = narrow ? 'pointer' : '';
      return fitted;
    }

    function refresh() {
      if (!open) return;
      clearGeometry();
      paint(preferred || rect());
    }

    function save() {
      try {
        if (preferred) localStorage.setItem(KEY, JSON.stringify(preferred));
        else localStorage.removeItem(KEY);
      } catch (_) { status.textContent = 'Layout is kept for this page. Browser storage is unavailable.'; }
    }

    function change(kind, dx, dy, start = rect()) {
      const box = {...start};
      if (kind === 'move') { box.x += dx; box.y += dy; }
      else {
        box.width += dx; box.height += dy;
        const view = viewport();
        if (view.width >= 580) {
          box.width = Math.min(box.width, view.x + view.width - start.x - 6);
          box.height = Math.min(box.height, view.y + view.height - start.y - 6);
        }
      }
      if (viewport().width < 580) mobileHeight = box.height;
      const fitted = paint(box);
      if (viewport().width >= 580) preferred = fitted;
    }

    function showControls(show, focus = false) {
      controls.hidden = !show;
      for (const handle of [move, resize]) handle.setAttribute('aria-expanded', String(show));
      if (show && focus) controls.querySelector('button:not(:disabled)')?.focus();
    }

    function endGesture(cancel = false) {
      if (!gesture) return;
      const current = gesture;
      gesture = null;
      if (cancel) {
        preferred = current.preferred;
        mobileHeight = current.mobileHeight;
        paint(current.rect);
      } else if (current.moved) save();
      root.classList.remove('consul-window-dragging');
      if (current.handle.hasPointerCapture(current.id)) current.handle.releasePointerCapture(current.id);
    }

    for (const [handle, kind] of [[move, 'move'], [resize, 'resize']]) {
      handle.addEventListener('pointerdown', event => {
        if (!open || gesture || !event.isPrimary || event.button !== 0) return;
        suppressClick = false;
        gesture = {id: event.pointerId, handle, x: event.clientX, y: event.clientY, rect: rect(), preferred, mobileHeight, moved: false};
        handle.setPointerCapture(event.pointerId);
        handle.focus({preventScroll: true});
        event.preventDefault();
      });
      handle.addEventListener('pointermove', event => {
        if (!gesture || event.pointerId !== gesture.id) return;
        const dx = event.clientX - gesture.x, dy = event.clientY - gesture.y;
        if (!gesture.moved && Math.hypot(dx, dy) < 4) return;
        gesture.moved = true;
        suppressClick = true;
        showControls(false);
        root.classList.add('consul-window-dragging');
        change(kind, dx / zoom(), dy / zoom(), gesture.rect);
      });
      handle.addEventListener('pointerup', event => { if (event.pointerId === gesture?.id) endGesture(); });
      handle.addEventListener('pointercancel', event => { if (event.pointerId === gesture?.id) endGesture(true); });
      handle.addEventListener('lostpointercapture', event => { if (event.pointerId === gesture?.id) endGesture(); });
      handle.addEventListener('click', event => {
        if (suppressClick && event.detail) { suppressClick = false; return; }
        showControls(controls.hidden, true);
      });
      handle.addEventListener('keydown', event => {
        const steps = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]};
        if (!steps[event.key]) return;
        event.preventDefault();
        const [dx, dy] = steps[event.key], step = event.shiftKey ? 40 : 10;
        change(kind, dx * step, dy * step);
        save();
      });
    }

    for (const [label, kind, dx, dy] of [
      ['Left', 'move', -40, 0], ['Right', 'move', 40, 0], ['Up', 'move', 0, -40], ['Down', 'move', 0, 40],
      ['Narrower', 'resize', -40, 0], ['Wider', 'resize', 40, 0], ['Shorter', 'resize', 0, -40], ['Taller', 'resize', 0, 40],
    ]) {
      const item = button(label, `${kind === 'move' ? 'Move CONSUL' : 'Resize CONSUL'} ${label.toLowerCase()}`, '');
      if (kind === 'move' || dx) item.dataset.desktopLayout = '';
      item.addEventListener('click', () => { change(kind, dx, dy); save(); });
      controls.appendChild(item);
    }
    const reset = button('Reset', 'Reset CONSUL layout', '');
    reset.addEventListener('click', () => { preferred = null; mobileHeight = null; save(); refresh(); });
    const dock = button('Dock', 'Dock CONSUL', '');
    dock.addEventListener('click', onDock);
    const done = button('Done', 'Close layout controls', '');
    done.addEventListener('click', () => { showControls(false); move.focus(); });
    controls.append(reset, dock, done, status);

    root.addEventListener('keydown', event => {
      if (event.key !== 'Escape' || (!gesture && controls.hidden)) return;
      event.preventDefault();
      event.stopPropagation();
      endGesture(true);
      showControls(false);
      move.focus();
    });
    root.addEventListener('pointerdown', event => {
      if (event.target !== move && event.target !== resize && !controls.contains(event.target)) showControls(false);
    });
    root.addEventListener('focusout', event => { if (!root.contains(event.relatedTarget)) showControls(false); });
    window.addEventListener('blur', () => endGesture());
    const refit = () => { endGesture(); refresh(); };
    window.addEventListener('resize', refit);
    window.visualViewport?.addEventListener('resize', refit);
    window.visualViewport?.addEventListener('scroll', refit);
    window.addEventListener('pagehide', () => endGesture());
    window.addEventListener('pageshow', refresh);

    return {setOpen(value) {
      endGesture();
      open = Boolean(value);
      showControls(false);
      if (open) refresh();
      else { clearGeometry(); root.classList.remove('consul-window-compact'); }
    }};
  }

  window.LibertariumConsulWindow = {attach};
})();
