/* Global toast notification helper */

let toastTimer = null;

export function showToast(iconHtml, message, duration = 3000) {
  const toastEl = document.getElementById('toast');
  const iconEl = document.getElementById('toastIcon');
  const msgEl = document.getElementById('toastMsg');
  if (!toastEl || !iconEl || !msgEl) return;

  iconEl.innerHTML = iconHtml;
  msgEl.textContent = message;
  toastEl.classList.add('show');

  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    toastEl.classList.remove('show');
  }, duration);
}
