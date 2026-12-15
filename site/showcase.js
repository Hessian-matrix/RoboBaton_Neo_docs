// Links work as standalone tours without JS. A normal click opens the model in place.
for (const application of document.querySelectorAll('[data-application]')) {
  const preview = application.querySelector('.tour-preview');
  const stage = application.querySelector('.tour-stage');
  const close = stage.querySelector('.tour-close');
  const separate = stage.querySelector('.tour-link');
  let opener;

  for (const link of preview.querySelectorAll('[data-tour]')) {
    link.addEventListener('click', event => {
      if (event.defaultPrevented || event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      opener = link;
      const frame = document.createElement('iframe');
      frame.title = preview.querySelector('h2').textContent;
      frame.allowFullscreen = true;
      frame.referrerPolicy = 'no-referrer';
      frame.src = link.href;
      separate.href = link.href;
      preview.hidden = true;
      stage.hidden = false;
      stage.append(frame);
      application.setAttribute('aria-labelledby', stage.querySelector('h2').id);
      stage.scrollIntoView({block: 'nearest'});
      frame.focus({preventScroll: true});
    });
  }
  // Keep the standalone link on the selected camera without reloading the iframe.
  window.addEventListener('message', event => {
    const frame = stage.querySelector('iframe');
    // window.origin matches the opaque origin used for local file previews too.
    if (event.origin !== window.origin || !frame || event.source !== frame.contentWindow) return;
    const {view, mode} = event.data;
    if (!Number.isInteger(view) || view < 1) return;
    const url = new URL(separate.href);
    url.searchParams.set('shot', view);
    if (['map', 'walk', 'chase'].includes(mode)) url.searchParams.set('mode', mode);
    else url.searchParams.delete('mode');
    separate.href = url.href;
  });
  close.addEventListener('click', () => {
    stage.querySelector('iframe').remove();
    stage.hidden = true;
    preview.hidden = false;
    application.setAttribute('aria-labelledby', preview.querySelector('h2').id);
    opener.focus({preventScroll: true});
    preview.scrollIntoView({block: 'nearest'});
  });
}


// Copy the install prompt from the page. The prompt stays selectable, so a
// blocked clipboard on file:// still has a manual fallback.
for (const button of document.querySelectorAll('[data-copy-target]')) {
  const target = document.getElementById(button.dataset.copyTarget);
  if (!target) continue;
  const status = button.closest('.ai-prompt')?.querySelector('.ai-prompt-status');
  const announce = message => { if (status) status.textContent = message; };
  button.addEventListener('click', async () => {
    const text = target.textContent.trim();
    announce('');
    if (!text) {
      announce(button.dataset.empty || '');
      return;
    }
    if (navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(text);
        announce(button.dataset.copied || '');
        return;
      } catch (_) {}
    }
    const selection = window.getSelection();
    const range = document.createRange();
    range.selectNodeContents(target);
    selection.removeAllRanges();
    selection.addRange(range);
    target.focus({preventScroll: true});
    announce(button.dataset.manual || '');
  });
}
