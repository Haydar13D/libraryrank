/* Shared modal shell controller & async request guard */

let activeModalRequestId = 0;

export function nextModalRequestId() {
  activeModalRequestId += 1;
  return activeModalRequestId;
}

export function getActiveModalRequestId() {
  return activeModalRequestId;
}

export function openModal(html = null) {
  if (html !== null) {
    const body = document.getElementById('modalBody');
    if (body) body.innerHTML = html;
  }
  document.getElementById('modalOverlay')?.classList.add('open');
}

export function closeModal() {
  document.getElementById('modalOverlay')?.classList.remove('open');
}

export function initModalShell() {
  document.getElementById('modalOverlay')?.addEventListener('click', (e) => {
    if (e.target === e.currentTarget) closeModal();
  });
  document.getElementById('modalClose')?.addEventListener('click', closeModal);
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeModal();
  });
}
