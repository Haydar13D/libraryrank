/* Reward point redemption modal flow */

import { ICONS } from '@app/icons';
import { closeModal, getActiveModalRequestId, nextModalRequestId, openModal } from '@app/modal';
import { showToast } from '@app/toast';
import { escapeHtml, getAuthUser, getCsrfToken } from '@app/utils';

function renderRedeemSuccessStep(claimCode, name, cost, remainingPoints) {
  const target = document.getElementById('redeemStepContainer');
  if (!target) return;
  const safeCode = escapeHtml(claimCode || '');
  const safeRewardName = escapeHtml(name || '');
  const qrUrl = `https://api.qrserver.com/v1/create-qr-code/?size=160x160&data=${encodeURIComponent(claimCode || '')}`;

  showToast(ICONS.celebration(22, 'var(--green)'), 'Penukaran poin berhasil!');

  target.innerHTML = `
    <div style="text-align:center; padding:8px 0;">
      <div style="font-size:3rem; color:var(--green); margin-bottom:14px; display:flex; justify-content:center;">${ICONS.celebration(48, 'var(--green)')}</div>
      <h3 style="font-size:1.25rem; font-weight:800; color:var(--text); margin-bottom:8px;">Penukaran Berhasil!</h3>
      <p style="font-size:0.88rem; color:var(--muted); margin-bottom:22px; line-height:1.5;">
        Merchandise: <strong style="color:var(--text);">${safeRewardName}</strong><br>
        Saldo belanja poin Anda berhasil dipotong <strong style="color:var(--gold);">${Number(cost || 0).toLocaleString()} XP</strong>.<br>
        Sisa saldo belanja Anda: <strong>${Number(remainingPoints ?? 0).toLocaleString()} XP</strong>.<br>
        <span style="display:inline-block; margin-top:6px; font-size:0.8rem; color:var(--green); font-weight:700;">★ Peringkat &amp; Skor Klasemen Anda tetap aman &amp; tidak berkurang!</span>
      </p>

      <div style="background:white; display:inline-block; padding:14px; border-radius:12px; box-shadow:0 8px 24px rgba(0,0,0,0.1); margin-bottom:20px; border:1px solid var(--border);">
        <img src="${qrUrl}" alt="${safeCode}" style="width:160px; height:160px; display:block;">
      </div>

      <div style="background:var(--surface2); border:1px dashed var(--border); padding:12px; border-radius:8px; display:block; font-family:monospace; font-weight:800; font-size:1.15rem; letter-spacing:2px; color:var(--text); margin-bottom:20px; width:100%;">
        ${safeCode}
      </div>

      <p style="font-size:0.82rem; line-height:1.6; color:var(--muted); margin-bottom:24px; max-width:92%; margin-left:auto; margin-right:auto;">
        Silakan tunjukkan Kode Unik atau QR Code di atas beserta <strong>KTM / Kartu Identitas Anda</strong> kepada petugas di <strong>Meja Sirkulasi</strong> untuk pengambilan merchandise.
      </p>

      <button type="button" id="btnRedeemFinish" style="width:100%; height:48px; background:var(--primary); border:none; color:white; border-radius:8px; font-family:inherit; font-size:0.92rem; font-weight:700; cursor:pointer; transition:opacity 0.15s;">Selesai</button>
    </div>
  `;

  document.getElementById('btnRedeemFinish')?.addEventListener('click', () => {
    closeModal();
    window.dispatchEvent(new CustomEvent('librank:refresh'));
  });
}

export async function openRedeemModal(rewardId, rewardName, rewardCost, rewardStock) {
  const requestId = nextModalRequestId();
  const auth = getAuthUser();
  const costNum = Number(rewardCost) || 0;
  const stockNum = Number(rewardStock) || 0;
  const rewardNameSafe = escapeHtml(rewardName || '');

  openModal(`
    <div class="redeem-modal-wrapper" style="text-align:left;">
      <div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:20px; padding-right:32px;">
        <h2 style="display:flex; align-items:center; gap:10px; margin:0; font-size:1.3rem; color:var(--text); font-weight:800;">
          ${ICONS.gift(24, 'var(--gold)')}
          Tukar Poin / Redeem
        </h2>
      </div>

      <div style="background:var(--surface2); padding:16px 18px; border-radius:10px; border:1px solid var(--border); margin-bottom:20px;">
        <h4 style="margin:0 0 10px 0; font-size:1rem; color:var(--text); font-weight:700; display:flex; align-items:center; gap:8px;">
          ${ICONS.gift(18, 'var(--gold)')} ${rewardNameSafe}
        </h4>
        <div style="display:flex; justify-content:space-between; align-items:center; font-size:0.85rem; color:var(--muted); padding-top:10px; border-top:1px solid var(--border-subtle);">
          <span>Biaya Penukaran: <strong style="color:var(--gold); font-size:0.92rem; font-weight:800;">${costNum.toLocaleString()} XP</strong></span>
          <span>Tersedia: <strong style="color:var(--text); font-weight:700;">${stockNum} unit</strong></span>
        </div>
      </div>

      <div id="redeemStepContainer"></div>
    </div>
  `);

  const stepContainer = document.getElementById('redeemStepContainer');
  if (!stepContainer) return;

  if (!auth.isAuthenticated) {
    const loginUrl = escapeHtml(auth.loginUrl || '/accounts/login/?next=/');
    stepContainer.innerHTML = `
      <div style="background:var(--surface2); border:1px solid var(--border); border-radius:10px; padding:18px; text-align:center;">
        <div style="display:flex; justify-content:center; margin-bottom:10px; color:var(--primary);">${ICONS.lock(28, 'var(--primary)')}</div>
        <p style="font-size:0.9rem; line-height:1.55; color:var(--text); margin-bottom:18px;">
          Untuk keamanan saldo poin Anda, silakan masuk menggunakan Akun SSO UMS terlebih dahulu.
        </p>
        <a href="${loginUrl}" style="width:100%; height:46px; background:var(--primary); color:#fff; border-radius:8px; font-family:inherit; font-size:0.92rem; font-weight:700; text-decoration:none; display:inline-flex; align-items:center; justify-content:center; gap:8px;">
          ${ICONS.shield(18, '#fff')} Masuk dengan SSO UMS
        </a>
      </div>
    `;
    return;
  }

  if (!auth.memberId) {
    stepContainer.innerHTML = `
      <div style="background:rgba(245,158,11,0.08); border:1px solid rgba(245,158,11,0.3); border-radius:10px; padding:16px; font-size:0.88rem; line-height:1.55; color:var(--text);">
        Akun Anda (<strong>${escapeHtml(auth.name || 'Pengguna')}</strong>) belum terhubung dengan kartu anggota perpustakaan (Member ID). Silakan hubungi petugas di <strong>Meja Sirkulasi</strong> untuk verifikasi data keanggotaan.
      </div>
    `;
    return;
  }

  const userNameSafe = escapeHtml(auth.name || auth.memberId);
  const memberIdSafe = escapeHtml(auth.memberId);
  stepContainer.innerHTML = `
    <div style="background:var(--surface2); border:1px solid var(--border); border-radius:10px; padding:14px 16px; margin-bottom:16px; display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap;">
      <div style="display:flex; align-items:center; gap:10px;">
        <span style="color:var(--primary); display:flex; align-items:center;">${ICONS.idCard(20, 'var(--primary)')}</span>
        <div>
          <div style="font-size:0.9rem; font-weight:700; color:var(--text);">${userNameSafe}</div>
          <div style="font-size:0.76rem; color:var(--muted);">${memberIdSafe}</div>
        </div>
      </div>
      <div id="redeemLiveBalance" style="font-size:0.82rem; color:var(--muted); font-weight:600; display:flex; align-items:center; gap:6px;">
        ${ICONS.spinner(15, 'var(--primary)')} Memuat saldo...
      </div>
    </div>
    <div id="redeemActionArea"></div>
  `;

  try {
    const res = await fetch(`/api/member/${encodeURIComponent(auth.memberId)}/`);
    if (requestId !== getActiveModalRequestId()) return;

    const actionArea = document.getElementById('redeemActionArea');
    const balanceEl = document.getElementById('redeemLiveBalance');
    if (!actionArea || !balanceEl) return;

    if (!res.ok) {
      balanceEl.innerHTML = `<span style="color:var(--muted);">Tidak terhubung</span>`;
      actionArea.innerHTML = `
        <div style="background:rgba(245,158,11,0.08); border:1px solid rgba(245,158,11,0.3); border-radius:10px; padding:14px 16px; font-size:0.86rem; line-height:1.55; color:var(--text);">
          Akun Anda belum terhubung dengan kartu anggota perpustakaan (Member ID <strong>${memberIdSafe}</strong> tidak ditemukan di profil anggota). Hubungi petugas Meja Sirkulasi bila perlu bantuan.
        </div>
      `;
      return;
    }

    const memberData = await res.json();
    if (requestId !== getActiveModalRequestId()) return;

    const availablePoints = Number(memberData.available_p ?? 0);
    balanceEl.innerHTML = `Saldo Belanja: <strong style="color:var(--gold); font-size:0.92rem;">${availablePoints.toLocaleString()} XP</strong>`;

    let blockMessage = '';
    if (stockNum <= 0) {
      blockMessage = 'Stok merchandise saat ini sudah habis.';
    } else if (availablePoints < costNum) {
      blockMessage = `Saldo Belanja Anda (${availablePoints.toLocaleString()} XP) belum mencukupi untuk penukaran ini (butuh ${costNum.toLocaleString()} XP).`;
    }

    const disabledAttr = blockMessage ? 'disabled' : '';
    const btnStyle = blockMessage
      ? 'background:var(--surface2); color:var(--muted); cursor:not-allowed; border:1px solid var(--border);'
      : 'background:var(--primary); color:white; cursor:pointer; border:none;';

    actionArea.innerHTML = `
      ${blockMessage ? `<div style="color:var(--orange); font-size:0.84rem; font-weight:600; margin-bottom:14px; padding:10px 14px; background:rgba(245,158,11,0.1); border:1px solid rgba(245,158,11,0.25); border-radius:8px;">${escapeHtml(blockMessage)}</div>` : ''}
      <div id="redeemError" style="color:var(--red); font-size:0.82rem; font-weight:600; margin-bottom:14px; display:none; padding:10px 14px; background:rgba(239,68,68,0.1); border:1px solid rgba(239,68,68,0.2); border-radius:8px;"></div>
      <button type="button" id="btnConfirmRedeem" ${disabledAttr} style="width:100%; height:48px; border-radius:8px; font-family:inherit; font-size:0.92rem; font-weight:700; display:flex; align-items:center; justify-content:center; gap:8px; transition:opacity 0.15s; ${btnStyle}">
        ${ICONS.check(18, blockMessage ? 'var(--muted)' : '#fff')} Konfirmasi &amp; Tukar Sekarang
      </button>
    `;

    const confirmBtn = document.getElementById('btnConfirmRedeem');
    if (confirmBtn && !blockMessage) {
      confirmBtn.addEventListener('click', async () => {
        const errDiv = document.getElementById('redeemError');
        confirmBtn.disabled = true;
        confirmBtn.innerHTML = `${ICONS.spinner(18, '#fff')} Memproses Penukaran...`;
        if (errDiv) errDiv.style.display = 'none';

        try {
          const response = await fetch('/api/redeem/submit/', {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              'X-CSRFToken': getCsrfToken(),
            },
            body: JSON.stringify({ reward_id: Number(rewardId) }),
          });
          const result = await response.json();
          if (requestId !== getActiveModalRequestId()) return;

          if (!response.ok || !result.success) {
            throw new Error(result.error || 'Terjadi kesalahan saat memproses penukaran poin.');
          }

          renderRedeemSuccessStep(
            result.code,
            result.reward_name || rewardName,
            result.points_cost ?? costNum,
            result.remaining_points,
          );
        } catch (error) {
          if (requestId !== getActiveModalRequestId()) return;
          if (errDiv) {
            errDiv.textContent = error.message;
            errDiv.style.display = 'block';
          }
          confirmBtn.disabled = false;
          confirmBtn.innerHTML = `${ICONS.check(18, '#fff')} Konfirmasi &amp; Tukar Sekarang`;
        }
      });
    }
  } catch {
    if (requestId !== getActiveModalRequestId()) return;
    const actionArea = document.getElementById('redeemActionArea');
    if (actionArea) {
      actionArea.innerHTML = `
        <div style="color:var(--red); font-size:0.84rem; font-weight:600; padding:12px 14px; background:rgba(239,68,68,0.1); border:1px solid rgba(239,68,68,0.2); border-radius:8px;">
          Gagal memuat Saldo Belanja Anda. Silakan tutup dan coba kembali.
        </div>
      `;
    }
  }
}

export function renderRewardsCatalogGrid(rewards, userXP, { wrapperStyle = 'margin-top:28px; text-align:left; border-top:1px solid var(--border); padding-top:22px;', titleText = 'Tukar Poin Merchandise' } = {}) {
  if (!rewards || !rewards.length) {
    return `
      <div style="padding:24px 12px; text-align:center; color:var(--muted); font-size:0.86rem;">
        Belum ada merchandise yang tersedia untuk penukaran saat ini.
      </div>
    `;
  }

  const hasXp = typeof userXP === 'number' && !Number.isNaN(userXP);
  return `
    <div class="modal-rewards" style="${wrapperStyle}">
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:14px; flex-wrap:wrap; gap:8px;">
        <h4 style="margin:0; font-size:0.85rem; color:var(--text); font-weight:700; text-transform:uppercase; letter-spacing:0.04em; display:flex; align-items:center; gap:6px;">
          ${ICONS.gift(18, 'var(--gold)')} ${escapeHtml(titleText)}
        </h4>
        ${hasXp ? `
          <span style="font-size:0.75rem; color:var(--gold); font-weight:700; background:var(--gold-bg); padding:3px 8px; border-radius:4px; border:1px solid rgba(245,158,11,0.3);">
            ${userXP.toLocaleString()} XP Tersedia
          </span>
        ` : ''}
      </div>

      <div style="display:grid; grid-template-columns:repeat(auto-fill, minmax(min(100%, 170px), 1fr)); gap:12px;">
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
          } else if (hasXp && userXP < rewardCost) {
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
  `;
}

export function bindCatalogRedeemButtons(container = document) {
  container.querySelectorAll('.btn-modal-redeem').forEach((btn) => {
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

function getDomRewardsFallback() {
  return [...document.querySelectorAll('#merchCarouselTrack .merch-slide[data-id]')].map((el) => ({
    id: Number(el.dataset.id),
    name: el.dataset.name || '',
    points_cost: Number(el.dataset.cost) || 0,
    stock: Number(el.dataset.stock) || 0,
    image_url: el.querySelector('img')?.getAttribute('src') || '',
  }));
}

export async function openMerchCatalogModal() {
  const requestId = nextModalRequestId();
  const auth = getAuthUser();
  const cachedWallet = window.__librankWallet;

  const renderCatalogContent = (rewards, userXP) => {
    openModal(`
      <div style="text-align:left;">
        <div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:14px; padding-right:32px;">
          <h2 style="display:flex; align-items:center; gap:10px; margin:0; font-size:1.25rem; color:var(--text); font-weight:800;">
            ${ICONS.gift(22, 'var(--gold)')}
            Katalog Penukaran Merchandise
          </h2>
        </div>
        ${renderRewardsCatalogGrid(rewards, userXP, {
          wrapperStyle: 'text-align:left; border-top:1px solid var(--border); padding-top:16px;',
          titleText: 'Pilih Merchandise',
        })}
      </div>
    `);
    const body = document.getElementById('modalBody');
    if (body) bindCatalogRedeemButtons(body);
  };

  if (cachedWallet?.rewards?.length) {
    renderCatalogContent(cachedWallet.rewards, cachedWallet.spendableXP);
    return;
  }

  if (auth.isAuthenticated && auth.memberId) {
    openModal(`
      <div style="padding:28px 12px; text-align:center; color:var(--muted); font-size:0.88rem;">
        <div style="display:inline-flex; align-items:center; gap:8px;">${ICONS.spinner(18, 'var(--primary)')} Memuat katalog &amp; saldo belanja...</div>
      </div>
    `);
    try {
      const res = await fetch(`/api/member/${encodeURIComponent(auth.memberId)}/`);
      if (requestId !== getActiveModalRequestId()) return;
      if (res.ok) {
        const data = await res.json();
        if (requestId !== getActiveModalRequestId()) return;
        const userXP = data.available_p !== undefined ? Number(data.available_p) : Number(data.total_p || 0);
        renderCatalogContent(data.rewards || getDomRewardsFallback(), userXP);
        return;
      }
    } catch {
      if (requestId !== getActiveModalRequestId()) return;
    }
  }

  renderCatalogContent(getDomRewardsFallback(), null);
}
