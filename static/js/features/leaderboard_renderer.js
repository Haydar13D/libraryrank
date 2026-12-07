/* Nominations, Stepped Podium, Tabular Leaderboard List, and Popular Books renderers */

import { BOOK_ICONS, ICONS, ROLE_COLORS } from '@app/icons';
import { escapeHtml, renderAvatarImg } from '@app/utils';

export function renderNominations(noms) {
  const container = document.getElementById('nominations');
  if (!container) return;

  const roleConfig = {
    student: { label: `${ICONS.school(16, 'var(--gold)')} Top Mahasiswa` },
    lecturer: { label: `${ICONS.user(16, 'var(--gold)')} Top Dosen` },
    staff: { label: `${ICONS.briefcase(16, 'var(--gold)')} Top Staff` },
  };

  container.innerHTML = Object.entries(roleConfig).map(([role, cfg]) => {
    const n = noms?.[role];
    if (!n) {
      return `<div class="nom-card"><div class="nom-label">${cfg.label}</div><div class="empty-state"><div class="icon">${ICONS.inbox(24)}</div><p>Belum ada data</p></div></div>`;
    }
    const { bg, text } = ROLE_COLORS[role];
    return `
      <div class="nom-card">
        <div class="nom-card-header">
          <div class="nom-label">${cfg.label}</div>
          <div style="color:var(--gold); display:flex; align-items:center;">${ICONS.crown(18, 'var(--gold)')}</div>
        </div>
        <div class="nom-card-body">
          <div class="nom-avatar-big" style="background:${bg};color:${text}">
            ${renderAvatarImg(n.name, n.id, n.initials, { bg, text, fontWeight: 800 })}
          </div>
          <div class="nom-info">
            <div class="nom-winner">${escapeHtml(n.name || '')}</div>
            <div class="nom-detail">${escapeHtml(n.faculty || '')}${n.title ? ' · ' + escapeHtml(n.title) : ''}</div>
            <div class="nom-xp-tag">${Number(n.visits).toLocaleString()} XP</div>
          </div>
        </div>
      </div>`;
  }).join('');
}

export function renderPodium(containerId, items, role, onSelectMember) {
  const el = document.getElementById(containerId);
  if (!el || !items || items.length < 2) {
    if (el) el.innerHTML = '';
    return;
  }

  const podiumConfig = [
    { idx: 1, cls: 'second', rank: 2, medalColor: '#94A3B8' },
    { idx: 0, cls: 'first', rank: 1, medalColor: '#F59E0B' },
    { idx: 2, cls: 'third', rank: 3, medalColor: '#B45309' },
  ];

  el.innerHTML = podiumConfig.map((cfg) => {
    const p = items[cfg.idx];
    if (!p) return '';
    const itemRole = p.role || role;
    const { bg, text } = ROLE_COLORS[itemRole] || ROLE_COLORS.student;
    const scoreVal = Number(p.total_p ?? p.visits ?? 0).toLocaleString();

    return `
      <div class="podium-item ${cfg.cls}" data-id="${escapeHtml(p.id || '')}" data-role="${escapeHtml(itemRole)}">
        <div class="podium-avatar-wrap">
          ${cfg.cls === 'first' ? `<div class="podium-crown">${ICONS.crown(28, '#F59E0B')}</div>` : ''}
          <div class="podium-avatar" style="border: 2px solid ${cfg.medalColor}; background:var(--surface2);">
            ${renderAvatarImg(p.name, p.id, p.initials, { bg, text, fontWeight: 800 })}
          </div>
        </div>
        <div class="podium-name">${escapeHtml(p.name || '')}</div>
        <div class="podium-dept">${escapeHtml(p.faculty || p.sub || '')}</div>
        <div class="podium-base">
          <div class="podium-rank-badge" style="color:${cfg.medalColor}">
            ${ICONS.medal(18, cfg.medalColor)}
            <span>#${cfg.rank}</span>
          </div>
          <div class="podium-xp-pill">
            ${ICONS.diamond(14, 'var(--blue)')}
            <strong>${scoreVal}</strong>
            <span style="font-size:0.75rem; color:var(--muted); font-weight:600;">XP</span>
          </div>
        </div>
      </div>`;
  }).join('');

  el.querySelectorAll('.podium-item').forEach((item) => {
    item.addEventListener('click', () => onSelectMember?.(item.dataset.id, item.dataset.role));
  });
}

export function renderList(containerId, items, forceRole, { scoreKey = 'visits', scoreLabel = 'visits', rankOffset = 0, onSelectMember } = {}) {
  const el = document.getElementById(containerId);
  if (!el) return;

  if (!items || !items.length) {
    el.innerHTML = `<div class="empty-state" style="padding:20px; text-align:center;"><div class="icon">${ICONS.inbox(28)}</div><p style="color:var(--muted); font-size:0.8rem; margin-top:4px;">Tidak ada data ditemukan.</p></div>`;
    return;
  }

  el.innerHTML = items.map((p, i) => {
    const role = forceRole || p.role;
    const { bg, text } = ROLE_COLORS[role] || ROLE_COLORS.student;
    const actualRank = i + rankOffset;
    const rankEl = actualRank === 0
      ? ICONS.medal(18, '#F59E0B')
      : actualRank === 1
        ? ICONS.medal(18, '#94A3B8')
        : actualRank === 2
          ? ICONS.medal(18, '#B45309')
          : `#${actualRank + 1}`;
    const rankCls = actualRank === 0 ? 'top1' : actualRank === 1 ? 'top2' : actualRank === 2 ? 'top3' : '';
    const dept = p.faculty || p.sub || '';
    const handle = `@${(p.id || '').toString().toLowerCase()}`;
    const nameSafe = escapeHtml(p.name || '');
    const handleSafe = escapeHtml(handle);
    const deptSafe = escapeHtml(dept);
    const subTitle = deptSafe ? `${handleSafe} · ${deptSafe}` : handleSafe;

    return `
      <div class="lb-item ${rankCls}" data-id="${escapeHtml(p.id || '')}" data-role="${escapeHtml(role)}">
        <div class="lb-col lb-col-rank ${rankCls}">${rankEl}</div>
        <div class="lb-col lb-col-user">
          <div class="lb-avatar" style="background:${bg};color:${text}">
            ${renderAvatarImg(p.name, p.id, p.initials, { bg, text, fontWeight: 700, fontSize: '0.8rem' })}
          </div>
          <div class="lb-info">
            <div class="lb-name" title="${nameSafe}">${nameSafe}</div>
            <div class="lb-sub" title="${subTitle}"><span>${handleSafe}</span><span class="lb-sub-dept">${deptSafe ? ` · ${deptSafe}` : ''}</span></div>
          </div>
        </div>
        <div class="lb-col lb-col-dept" title="${deptSafe}">${deptSafe || '-'}</div>
        <div class="lb-col lb-col-score">${Number(p[scoreKey] ?? p.visits ?? 0).toLocaleString()}${scoreLabel ? ` <span style="font-size:0.75em; font-weight:700; color:var(--muted);">${escapeHtml(scoreLabel)}</span>` : ''}</div>
      </div>`;
  }).join('');

  el.querySelectorAll('.lb-item').forEach((item, i) => {
    item.addEventListener('click', () => onSelectMember?.(item.dataset.id, item.dataset.role));
    item.style.opacity = '0';
    item.style.transform = 'translateY(4px)';
    setTimeout(() => {
      item.style.transition = 'opacity .12s ease, transform .12s ease';
      item.style.opacity = '1';
      item.style.transform = 'translateY(0)';
    }, i * 15);
  });
}

export function renderBooks(booksData) {
  const el = document.getElementById('booksList');
  if (!el) return;
  const max = Math.max(...(booksData || []).map((b) => b.borrows), 1);

  el.innerHTML = (booksData || []).map((b, i) => {
    const icon = BOOK_ICONS[b.category] || BOOK_ICONS.default;
    const pct = Math.round((b.borrows / max) * 100);
    return `
      <div class="book-item">
        <div class="book-rank">${i + 1}</div>
        <div class="book-icon">${icon}</div>
        <div class="book-info">
          <div class="book-title">${escapeHtml(b.title || '')}</div>
          <div class="book-author">${escapeHtml(b.author || '')} · ${escapeHtml(b.category || '')}</div>
        </div>
        <div class="book-bar-wrap">
          <div class="book-bar-track"><div class="book-bar-fill" style="width:0%" data-pct="${pct}%"></div></div>
          <div class="book-count">${b.borrows}×</div>
        </div>
      </div>`;
  }).join('');

  setTimeout(() => {
    el.querySelectorAll('.book-bar-fill').forEach((bar) => {
      bar.style.width = bar.dataset.pct;
    });
  }, 200);
}
