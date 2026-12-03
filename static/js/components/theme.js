/* Light/Dark theme controller */

import { ICONS } from '@app/icons';

function applyTheme(theme, iconEl, btnEl) {
  document.documentElement.setAttribute('data-theme', theme);
  localStorage.setItem('theme', theme);
  if (iconEl) {
    iconEl.innerHTML = theme === 'dark' ? ICONS.sun(20) : ICONS.moon(20);
  }
  if (btnEl) {
    btnEl.title = theme === 'dark'
      ? 'Ganti ke Mode Terang (Light Mode)'
      : 'Ganti ke Mode Gelap (Dark Mode)';
  }
}

export function initThemeToggle() {
  const themeBtn = document.getElementById('themeToggle');
  const themeIconContainer = document.getElementById('themeIconContainer');
  const initialTheme = localStorage.getItem('theme') || 'light';
  applyTheme(initialTheme, themeIconContainer, themeBtn);

  themeBtn?.addEventListener('click', () => {
    const currentTheme = document.documentElement.getAttribute('data-theme') || 'light';
    const nextTheme = currentTheme === 'dark' ? 'light' : 'dark';
    applyTheme(nextTheme, themeIconContainer, themeBtn);
    window.dispatchEvent(new CustomEvent('librank:themechange', { detail: { theme: nextTheme } }));
  });
}
