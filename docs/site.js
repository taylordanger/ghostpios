'use strict';
const copy = document.getElementById('copy-install');
const code = document.getElementById('install-code');
const status = document.getElementById('copy-status');
if (copy && code && status) {
  copy.addEventListener('click', async () => {
    try {
      if (!navigator.clipboard || !navigator.clipboard.writeText) throw new Error('Clipboard unavailable');
      await navigator.clipboard.writeText(code.textContent);
      copy.textContent = 'Copied';
      status.textContent = 'Installation commands copied to your clipboard.';
    } catch {
      const range = document.createRange();
      range.selectNodeContents(code);
      const selection = window.getSelection();
      if (selection) {
        selection.removeAllRanges();
        selection.addRange(range);
      }
      status.textContent = 'Commands selected. Press Ctrl+C or Command+C to copy.';
    }
  });
}
