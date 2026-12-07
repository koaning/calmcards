/*
 * Drag-and-drop image upload for card editors.
 *
 * Any <textarea data-image-drop> accepts image files dropped onto it:
 *   1. a `![uploading…]()` placeholder is inserted at the cursor,
 *   2. the file is POSTed to /media (session cookie + CSRF header),
 *   3. the placeholder becomes `![](/media/<sha256>)`.
 * On failure the placeholder is removed and an error is shown under the field.
 *
 * Listeners are delegated on `document`, so textareas rendered later (Alpine
 * modals, HTMX swaps) work without extra wiring. The textarea's `input` event
 * is fired after each change so Alpine x-model and live previews update.
 */
(function () {
  'use strict';

  const SELECTOR = 'textarea[data-image-drop]';
  const ACCEPTED = ['image/png', 'image/jpeg', 'image/webp', 'image/gif'];
  const MAX_BYTES = 5 * 1024 * 1024;
  const ACTIVE_CLASS = 'image-drop-active';
  let uploadCounter = 0;

  function csrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.content : '';
  }

  function isFileDrag(event) {
    const types = event.dataTransfer && event.dataTransfer.types;
    return !!types && Array.prototype.indexOf.call(types, 'Files') !== -1;
  }

  function targetTextarea(event) {
    return event.target instanceof Element ? event.target.closest(SELECTOR) : null;
  }

  // Replace value[from:to] with `text`, keep the caret where the user left it
  // (shifted if the edit happened before it), and notify Alpine/previews.
  function replaceRange(textarea, from, to, text, caret) {
    const value = textarea.value;
    let selStart = textarea.selectionStart;
    let selEnd = textarea.selectionEnd;
    const delta = text.length - (to - from);
    if (caret !== undefined) {
      selStart = selEnd = caret;
    } else {
      if (selStart >= to) selStart += delta; else if (selStart > from) selStart = from;
      if (selEnd >= to) selEnd += delta; else if (selEnd > from) selEnd = from;
    }
    textarea.value = value.slice(0, from) + text + value.slice(to);
    textarea.setSelectionRange(selStart, selEnd);
    textarea.dispatchEvent(new Event('input', { bubbles: true }));
  }

  function insertAtCursor(textarea, text) {
    const value = textarea.value;
    const start = textarea.selectionStart ?? value.length;
    const end = textarea.selectionEnd ?? start;
    // Images are block content: keep them on their own line.
    const before = start > 0 && value[start - 1] !== '\n' ? '\n' : '';
    const after = end < value.length && value[end] !== '\n' ? '\n' : '';
    const inserted = before + text + after;
    replaceRange(textarea, start, end, inserted, start + before.length + text.length);
  }

  function replacePlaceholder(textarea, placeholder, replacement) {
    const value = textarea.value;
    const idx = value.indexOf(placeholder);
    if (idx === -1) return false; // the user deleted it meanwhile
    let from = idx;
    let to = idx + placeholder.length;
    if (!replacement) {
      // Also drop the line break we added around the placeholder.
      if (value[to] === '\n') to += 1;
      else if (from > 0 && value[from - 1] === '\n') from -= 1;
    }
    replaceRange(textarea, from, to, replacement);
    return true;
  }

  function errorElement(textarea) {
    let el = textarea.nextElementSibling;
    if (!el || !el.classList.contains('image-drop-error')) {
      el = document.createElement('div');
      el.className = 'image-drop-error';
      el.setAttribute('role', 'alert');
      el.dataset.testid = 'image-drop-error';
      textarea.insertAdjacentElement('afterend', el);
    }
    return el;
  }

  function showError(textarea, message) {
    const el = errorElement(textarea);
    el.textContent = message;
    clearTimeout(el._hideTimer);
    el._hideTimer = setTimeout(() => el.remove(), 8000);
  }

  function clearError(textarea) {
    const el = textarea.nextElementSibling;
    if (el && el.classList.contains('image-drop-error')) el.remove();
  }

  async function uploadFile(file) {
    const body = new FormData();
    body.append('file', file, file.name || 'image');
    const resp = await fetch('/media', {
      method: 'POST',
      body,
      credentials: 'same-origin',
      headers: { 'X-CSRFToken': csrfToken() },
    });
    let data = null;
    try { data = await resp.json(); } catch (e) { /* non-JSON error page */ }
    if (!resp.ok || !data || !data.success) {
      throw new Error((data && data.error) || `Upload failed (${resp.status}).`);
    }
    return data;
  }

  async function handleFile(textarea, file) {
    if (!ACCEPTED.includes(file.type)) {
      showError(textarea, `${file.name || 'File'}: only PNG, JPEG, WebP and GIF images can be added.`);
      return;
    }
    if (file.size > MAX_BYTES) {
      showError(textarea, `${file.name || 'Image'} is larger than 5 MB.`);
      return;
    }
    uploadCounter += 1;
    // Unique per upload so several concurrent drops each find their own spot.
    const placeholder = uploadCounter === 1 ? '![uploading…]()' : `![uploading… ${uploadCounter}]()`;
    insertAtCursor(textarea, placeholder);
    try {
      const data = await uploadFile(file);
      replacePlaceholder(textarea, placeholder, data.markdown);
    } catch (err) {
      replacePlaceholder(textarea, placeholder, '');
      showError(textarea, `Couldn't upload ${file.name || 'image'}: ${err.message}`);
    }
  }

  // --- drag feedback --------------------------------------------------------
  // dragenter/dragleave fire for every child boundary; textareas have none, but
  // track depth anyway so the highlight never flickers.
  const depth = new WeakMap();

  document.addEventListener('dragenter', (event) => {
    const textarea = targetTextarea(event);
    if (!textarea || !isFileDrag(event)) return;
    event.preventDefault();
    depth.set(textarea, (depth.get(textarea) || 0) + 1);
    textarea.classList.add(ACTIVE_CLASS);
  });

  document.addEventListener('dragover', (event) => {
    const textarea = targetTextarea(event);
    if (!textarea || !isFileDrag(event)) return;
    event.preventDefault(); // required for the drop event to fire
    event.dataTransfer.dropEffect = 'copy';
    textarea.classList.add(ACTIVE_CLASS);
  });

  document.addEventListener('dragleave', (event) => {
    const textarea = targetTextarea(event);
    if (!textarea) return;
    const d = (depth.get(textarea) || 1) - 1;
    depth.set(textarea, d);
    if (d <= 0) textarea.classList.remove(ACTIVE_CLASS);
  });

  document.addEventListener('drop', (event) => {
    const textarea = targetTextarea(event);
    if (!textarea || !isFileDrag(event)) return;
    event.preventDefault(); // don't let the browser open the file
    depth.set(textarea, 0);
    textarea.classList.remove(ACTIVE_CLASS);
    clearError(textarea);
    textarea.focus();
    // handleFile inserts its placeholder synchronously, so several files land
    // in drop order, one after another, while their uploads run in parallel.
    Array.from(event.dataTransfer.files || []).forEach((file) => handleFile(textarea, file));
  });

  document.addEventListener('dragend', () => {
    document.querySelectorAll(`.${ACTIVE_CLASS}`).forEach((el) => el.classList.remove(ACTIVE_CLASS));
  });

  window.CalmCardsImageDrop = { handleFile };
})();
