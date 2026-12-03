/* Left-rail debounced search & instant Quick Search dropdown */

import { ICONS, ROLE_COLORS } from '@app/icons';
import { renderAvatarImg } from '@app/utils';

export function initSearchBar({ onSearchChange, onSelectMember }) {
  const searchInput = document.getElementById('searchInput');
  const quickCard = document.getElementById('searchResultQuick');
  const searchIcon = document.getElementById('heroSearchIcon');
  let searchTimer = null;

  async function updateQuickSearch(q) {
    if (!quickCard) return;
    if (!q || q.length < 3) {
      quickCard.style.display = 'none';
      if (searchIcon) searchIcon.innerHTML = ICONS.search(16, 'var(--muted)');
      return;
    }

    if (searchIcon) searchIcon.innerHTML = ICONS.spinner(16, 'var(--primary)');

    try {
      const params = new URLSearchParams({ q });
      const res = await fetch(`/api/overview/?${params}`);
      const data = await res.json();
      if (data.leaderboard && data.leaderboard.length > 0) {
        const p = data.leaderboard[0];
        document.getElementById('quickName').textContent = p.name;
        document.getElementById('quickFaculty').textContent = `${p.id} • ${p.faculty || ''}`;
        document.getElementById('quickXP').textContent = `${p.visits} XP`;

        const role = p.role || 'student';
        const { bg, text } = ROLE_COLORS[role] || ROLE_COLORS.student;
        const qAvatar = document.getElementById('quickAvatar');
        qAvatar.style.background = bg;
        qAvatar.style.color = text;
        qAvatar.style.overflow = 'hidden';
        qAvatar.innerHTML = renderAvatarImg(p.name, p.id, p.initials, { bg, text, fontWeight: 700 });

        quickCard.style.display = 'flex';
        quickCard.style.cursor = 'pointer';
        quickCard.onclick = () => onSelectMember?.(p.id, role);
        quickCard.onmouseenter = () => { quickCard.style.transform = 'translateY(-2px)'; };
        quickCard.onmouseleave = () => { quickCard.style.transform = 'translateY(0)'; };
      } else {
        quickCard.style.display = 'none';
      }
    } catch {
      // Ignore network hiccup during live typing
    } finally {
      if (searchIcon) searchIcon.innerHTML = ICONS.search(16, 'var(--muted)');
    }
  }

  searchInput?.addEventListener('input', (e) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      const q = e.target.value;
      onSearchChange?.(q);
      updateQuickSearch(q);
    }, 350);
  });

  return searchInput?.value || '';
}
