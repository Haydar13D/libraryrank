/* Member Profile Detail & Quick Redeem Modal */

import { ICONS, ROLE_COLORS, getBadgeIconHtml } from '@app/icons';
import { nextModalRequestId, openModal } from '@app/modal';
import { openRedeemModal } from '@app/redeem';
import { escapeHtml, formatIndoDateShort, renderAvatarImg } from '@app/utils';

export function renderMemberModal(data, role) {
  nextModalRequestId();
  const { text } = ROLE_COLORS[role] || ROLE_COLORS.student;
  const badges = data.badges || [];
  const rewards = data.rewards || [];
  const userXP = data.available_p !== undefined ? data.available_p : (data.total_p || 0);
  const totalXP = data.total_p !== undefined ? data.total_p : (data.visits_total || 0);

  const safeName = escapeHtml(data.name || '');
  const safeId = escapeHtml(data.id || '');
  const safeFaculty = escapeHtml(data.faculty || data.department || '');
  const safeYear = escapeHtml(data.year || '');
  const lbResetLabel = data.leaderboard_reset_date ? `Aktif sejak ${formatIndoDateShort(data.leaderboard_reset_date)}` : '';
  const walletPrefix = data.wallet_reset_mode === 'never' ? 'Akumulasi sejak' : 'Aktif sejak';
  const walletResetLabel = data.wallet_reset_date ? `${walletPrefix} ${formatIndoDateShort(data.wallet_reset_date)}` : '';

  const lvl = data.level || { name: 'Visitor', progress_perc: 0, current_xp: 0, max_xp: 100, color: '#95a5a6' };

  const rewardsHtml = rewards.length ? `
    <div class="modal-rewards" style="margin-top:28px; text-align:left; border-top:1px solid var(--border); padding-top:22px;">
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:14px; flex-wrap:wrap; gap:8px;">
        <h4 style="margin:0; font-size:0.85rem; color:var(--text); font-weight:700; text-transform:uppercase; letter-spacing:0.04em; display:flex; align-items:center; gap:6px;">
          ${ICONS.gift(18, 'var(--gold)')} Tukar Poin Merchandise
        </h4>
        <span style="font-size:0.75rem; color:var(--gold); font-weight:700; background:var(--gold-bg); padding:3px 8px; border-radius:4px; border:1px solid rgba(245,158,11,0.3);">
          ${userXP.toLocaleString()} XP Tersedia
        </span>
      </div>

      <div style="display:grid; grid-template-columns:repeat(auto-fill, minmax(200px, 1fr)); gap:12px;">
        ${rewards.map((r) => {
          const rewardNameSafe = escapeHtml(r.name || '');
          const rewardImgSafe = escapeHtml(r.image_url || '');
          const rewardCost = Number(r.points_cost) || 0;
          const rewardStock = Number(r.stock) || 0;
          let btnText = 'Tukar Sekarang';
          let btnStyle = 'background:var(--primary); color:#fff; cursor:pointer;';
          let disabled = '';

          if (rewardStock <= 0) {
            btnText = 'Stok Habis';
            btnStyle = 'background:var(--surface2); color:var(--muted); cursor:not-allowed; border:1px solid var(--border);';
            disabled = 'disabled';
          } else if (userXP < rewardCost) {
            btnText = `Kurang ${rewardCost - userXP} XP`;
            btnStyle = 'background:var(--surface2); color:var(--muted); cursor:not-allowed; border:1px solid var(--border);';
            disabled = 'disabled';
          }

          return `
            <div style="background:var(--surface2); border:1px solid var(--border); border-radius:10px; padding:12px; display:flex; flex-direction:column; justify-content:space-between;">
              <div>
                <div style="width:100%; height:90px; background:var(--surface); border-radius:6px; display:flex; align-items:center; justify-content:center; margin-bottom:10px; overflow:hidden;">
                  <img src="${rewardImgSafe}" alt="${rewardNameSafe}" style="max-width:85%; max-height:85%; object-fit:contain;" onerror="this.src='https://placehold.co/120x80/1e2230/949cae?text=${encodeURIComponent(r.name || '').replace(/'/g, '%27')}';">
                </div>
                <div style="font-weight:700; font-size:0.85rem; color:var(--text); margin-bottom:4px; line-height:1.3;">${rewardNameSafe}</div>
                <div style="display:flex; justify-content:space-between; align-items:center; font-size:0.75rem; margin-bottom:10px;">
                  <span style="color:var(--gold); font-weight:800; font-variant-numeric:tabular-nums;">${rewardCost} XP</span>
                  <span style="color:var(--muted);">Stok: ${rewardStock}</span>
                </div>
              </div>
              <button type="button" ${disabled} class="btn-modal-redeem" data-reward-id="${Number(r.id)}" data-reward-name="${rewardNameSafe}" data-reward-cost="${rewardCost}" data-reward-stock="${rewardStock}"
                style="width:100%; padding:8px 10px; border-radius:6px; border:none; font-family:inherit; font-size:0.78rem; font-weight:700; transition:opacity 0.15s; ${btnStyle}">
                ${btnText}
              </button>
            </div>
          `;
        }).join('')}
      </div>
    </div>
  ` : '';

  openModal(`
    <div id="captureCard" style="padding:4px 0 10px; text-align:center;">
      <div class="modal-avatar" style="border: 3px solid ${lvl.color}; background:var(--surface2); margin:0 auto 14px; width:76px; height:76px; border-radius:50%; overflow:hidden; display:flex; align-items:center; justify-content:center;">
        ${renderAvatarImg(data.name, data.id, data.initials, { text, fontWeight: 800, fontSize: '1.6rem' })}
      </div>
      <div class="modal-name" style="font-size:1.25rem; font-weight:800; color:var(--text); margin-bottom:4px;">${safeName}</div>
      <div class="modal-sub" style="font-size:0.82rem; color:var(--muted); margin-bottom:18px;">${safeId} · ${safeFaculty} ${safeYear ? '· ' + safeYear : ''}</div>

      <div style="margin: 18px auto 0; max-width: 90%;">
        <div style="display:flex; justify-content:space-between; align-items:flex-end; margin-bottom:8px; font-size:0.8rem; font-weight:700;">
          <span style="color:${lvl.color}; text-transform:uppercase; font-size:11px; letter-spacing:1px">${escapeHtml(lvl.name)}</span>
          <span style="color:var(--text); font-size:11px">${lvl.current_xp} / ${lvl.max_xp == lvl.current_xp ? 'MAX' : lvl.max_xp} XP</span>
        </div>
        <div style="height:8px; border-radius:4px; background:var(--surface2); border:1px solid var(--border); overflow:hidden;">
          <div style="height:100%; width:${lvl.progress_perc}%; background:${lvl.color}; transition: width 1s ease;"></div>
        </div>
      </div>

      <div class="modal-stats" style="margin-top:20px; display:flex; justify-content:center; gap:12px; flex-wrap:wrap;">
        <div class="modal-stat" style="min-width:105px; padding:8px 12px; background:var(--surface2); border:1px solid var(--border); border-radius:8px;">
          <strong style="color:var(--primary); font-size:1.15rem; display:block;">${totalXP.toLocaleString()} XP</strong>
          <span style="font-size:0.75rem; color:var(--muted); font-weight:600;">Skor Klasemen</span>
          ${lbResetLabel ? `<div style="font-size:0.68rem; color:var(--muted); margin-top:2px;">${escapeHtml(lbResetLabel)}</div>` : ''}
        </div>
        <div class="modal-stat" style="min-width:105px; padding:8px 12px; background:var(--surface2); border:1px solid rgba(245,158,11,0.3); border-radius:8px;">
          <strong style="color:var(--gold); font-size:1.15rem; display:block;">${userXP.toLocaleString()} XP</strong>
          <span style="font-size:0.75rem; color:var(--muted); font-weight:600;">Saldo Belanja</span>
          ${walletResetLabel ? `<div style="font-size:0.68rem; color:var(--muted); margin-top:2px;">${escapeHtml(walletResetLabel)}</div>` : ''}
        </div>
        <div class="modal-stat" style="min-width:85px; padding:8px 12px; background:var(--surface2); border:1px solid var(--border); border-radius:8px;">
          <strong style="color:${text}; font-size:1.15rem; display:block;">${Number(data.visits_total || 0)}</strong>
          <span style="font-size:0.75rem; color:var(--muted); font-weight:600;">Kunjungan</span>
        </div>
        <div class="modal-stat" style="min-width:85px; padding:8px 12px; background:var(--surface2); border:1px solid var(--border); border-radius:8px;">
          <strong style="color:var(--purple); font-size:1.15rem; display:block;">${Number(data.books_total || 0)}</strong>
          <span style="font-size:0.75rem; color:var(--muted); font-weight:600;">Buku Dipinjam</span>
        </div>
      </div>

      ${badges.length ? `
      <div class="modal-badges" style="margin-top:28px; text-align:left;">
        <h4 style="margin-bottom:14px;font-size:.82rem;color:var(--muted);text-transform:uppercase;letter-spacing:1px;text-align:center;display:flex;align-items:center;justify-content:center;gap:6px;font-weight:700;">
          ${ICONS.trophy(18, 'var(--gold)')} Prestasi / Badges
        </h4>
        <div style="display:flex; flex-direction:column; gap:12px;">
          ${badges.map((b) => `
            <div style="display:flex; align-items:center; gap:14px; padding:14px; border-radius:10px; border:1px solid var(--border); background:var(--surface2)">
              <div style="font-size:1.8rem; width:48px; height:48px; display:flex; align-items:center; justify-content:center; background:${b.image_url ? 'none' : b.color + '20'}; border-radius:50%;flex-shrink:0;">
                ${b.image_url ? `<img src="${escapeHtml(b.image_url)}" alt="${escapeHtml(b.name)}" style="width:100%; height:100%; object-fit:contain;">` : getBadgeIconHtml(b.icon)}
              </div>
              <div style="flex:1;">
                <div style="font-weight:700; color:var(--text); font-size:0.95rem; margin-bottom:2px;">${escapeHtml(b.name)}</div>
                <div style="font-size:.8rem; color:var(--muted);">${escapeHtml(b.desc)}</div>
              </div>
            </div>
          `).join('')}
        </div>
      </div>` : ''}

      ${rewardsHtml}
    </div>
  `);

  document.querySelectorAll('#modalBody .btn-modal-redeem').forEach((btn) => {
    btn.addEventListener('click', () => {
      openRedeemModal(
        Number(btn.dataset.rewardId),
        btn.dataset.rewardName || '',
        Number(btn.dataset.rewardCost) || 0,
        Number(btn.dataset.rewardStock) || 0,
      );
    });
  });
}

export async function fetchMemberDetail(memberId, role, { dateFrom = '', dateTo = '' } = {}) {
  try {
    const params = new URLSearchParams({ date_from: dateFrom, date_to: dateTo });
    const res = await fetch(`/api/member/${encodeURIComponent(memberId)}/?${params}`);
    const data = await res.json();
    renderMemberModal(data, role);
  } catch (e) {
    console.error(e);
  }
}
