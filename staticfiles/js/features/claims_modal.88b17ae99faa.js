/* Kupon Saya (My Claims) Modal */

import { ICONS } from '@app/icons';
import { getActiveModalRequestId, nextModalRequestId, openModal } from '@app/modal';
import { escapeHtml, formatIndoDateShort, getAuthUser } from '@app/utils';

export async function openMyClaimsModal() {
  const requestId = nextModalRequestId();
  const auth = getAuthUser();

  openModal(`
    <div style="text-align:left;">
      <div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:18px; padding-right:32px;">
        <h2 style="display:flex; align-items:center; gap:10px; margin:0; font-size:1.3rem; color:var(--text); font-weight:800;">
          ${ICONS.gift(24, 'var(--gold)')}
          Kupon Saya
        </h2>
      </div>
      <div id="myClaimsContainer" style="padding:18px 0; text-align:center; color:var(--muted); font-size:0.88rem;">
        <div style="display:inline-flex; align-items:center; gap:8px;">${ICONS.spinner(18, 'var(--primary)')} Memuat daftar kupon...</div>
      </div>
    </div>
  `);

  const claimsContainer = document.getElementById('myClaimsContainer');
  if (!claimsContainer) return;

  if (!auth.isAuthenticated) {
    const loginUrl = escapeHtml(auth.loginUrl || '/accounts/login/?next=/');
    claimsContainer.innerHTML = `
      <div style="background:var(--surface2); border:1px solid var(--border); border-radius:10px; padding:18px; text-align:center;">
        <p style="font-size:0.9rem; color:var(--text); margin-bottom:16px;">Silakan masuk dengan Akun SSO UMS untuk melihat daftar kupon penukaran Anda.</p>
        <a href="${loginUrl}" style="display:inline-flex; align-items:center; justify-content:center; gap:8px; padding:10px 18px; background:var(--primary); color:#fff; border-radius:8px; text-decoration:none; font-weight:700; font-size:0.88rem;">Masuk SSO UMS</a>
      </div>
    `;
    return;
  }

  if (!auth.memberId) {
    claimsContainer.innerHTML = `
      <div style="background:rgba(245,158,11,0.08); border:1px solid rgba(245,158,11,0.3); border-radius:10px; padding:16px; text-align:left; font-size:0.86rem; color:var(--text);">
        Akun Anda belum terhubung dengan kartu anggota perpustakaan (Member ID). Silakan hubungi petugas di Meja Sirkulasi.
      </div>
    `;
    return;
  }

  try {
    const res = await fetch('/api/redeem/my-claims/');
    if (requestId !== getActiveModalRequestId()) return;

    const result = await res.json();
    if (res.status === 401 || result.login_required) {
      const loginUrl = escapeHtml(auth.loginUrl || '/accounts/login/?next=/');
      claimsContainer.innerHTML = `
        <div style="background:var(--surface2); border:1px solid var(--border); border-radius:10px; padding:18px; text-align:center;">
          <p style="font-size:0.9rem; color:var(--text); margin-bottom:16px;">Sesi login Anda telah berakhir. Silakan masuk kembali.</p>
          <a href="${loginUrl}" style="display:inline-flex; align-items:center; justify-content:center; gap:8px; padding:10px 18px; background:var(--primary); color:#fff; border-radius:8px; text-decoration:none; font-weight:700; font-size:0.88rem;">Masuk SSO UMS</a>
        </div>
      `;
      return;
    }

    if (!res.ok || !result.success) {
      throw new Error(result.error || 'Gagal memuat daftar kupon.');
    }

    const claims = result.claims || [];
    if (!claims.length) {
      claimsContainer.innerHTML = `
        <div class="empty-state" style="padding:28px 16px;">
          <div class="icon" style="margin-bottom:8px;">${ICONS.inbox(34)}</div>
          <p style="color:var(--muted); font-size:0.88rem;">Belum ada kupon penukaran merchandise. Tukarkan Saldo Belanja XP Anda di katalog reward!</p>
        </div>
      `;
      return;
    }

    const statusMeta = {
      pending: { label: 'Pending', bg: 'rgba(245, 158, 11, 0.14)', color: '#F59E0B', border: 'rgba(245, 158, 11, 0.35)' },
      claimed: { label: 'Claimed', bg: 'rgba(34, 197, 94, 0.14)', color: 'var(--green)', border: 'rgba(34, 197, 94, 0.35)' },
      rejected: { label: 'Rejected', bg: 'rgba(239, 68, 68, 0.14)', color: 'var(--red)', border: 'rgba(239, 68, 68, 0.35)' },
    };

    claimsContainer.style.padding = '0';
    claimsContainer.style.textAlign = 'left';
    claimsContainer.innerHTML = `
      <div style="display:flex; flex-direction:column; gap:12px;">
        ${claims.map((c, idx) => {
          const st = statusMeta[c.status] || { label: c.status_display || c.status || 'Unknown', bg: 'var(--surface2)', color: 'var(--muted)', border: 'var(--border)' };
          const codeSafe = escapeHtml(c.code || '');
          const rewardSafe = escapeHtml(c.reward_name || '');
          const dateLabel = c.created_at ? formatIndoDateShort(c.created_at) : '-';
          const qrUrl = `https://api.qrserver.com/v1/create-qr-code/?size=140x140&data=${encodeURIComponent(c.code || '')}`;

          return `
            <div style="background:var(--surface2); border:1px solid var(--border); border-radius:10px; padding:14px 16px;">
              <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:10px; margin-bottom:8px; flex-wrap:wrap;">
                <div>
                  <div style="font-weight:700; font-size:0.95rem; color:var(--text);">${rewardSafe}</div>
                  <div style="font-size:0.76rem; color:var(--muted); margin-top:2px;">${escapeHtml(dateLabel)} · ${Number(c.points_spent || 0).toLocaleString()} XP</div>
                </div>
                <span style="display:inline-flex; align-items:center; padding:3px 10px; border-radius:999px; font-size:0.74rem; font-weight:700; background:${st.bg}; color:${st.color}; border:1px solid ${st.border};">
                  ${escapeHtml(st.label)}
                </span>
              </div>
              <div style="display:flex; align-items:center; justify-content:space-between; gap:10px; padding-top:10px; border-top:1px solid var(--border); flex-wrap:wrap;">
                <code style="font-family:monospace; font-size:0.86rem; font-weight:700; color:var(--text); background:var(--surface); border:1px dashed var(--border); padding:4px 10px; border-radius:6px; letter-spacing:1px;">${codeSafe}</code>
                <button type="button" class="btn-toggle-claim-qr header-btn header-btn-text" data-qr-target="claim-qr-${idx}" style="font-size:0.76rem; padding:5px 10px;">
                  Tampilkan QR
                </button>
              </div>
              <div id="claim-qr-${idx}" style="display:none; margin-top:12px; padding-top:12px; border-top:1px solid var(--border); text-align:center;">
                <div style="background:#fff; display:inline-block; padding:10px; border-radius:10px; border:1px solid var(--border); margin-bottom:8px;">
                  <img src="${qrUrl}" alt="${codeSafe}" style="width:140px; height:140px; display:block;">
                </div>
                <div style="font-size:0.76rem; color:var(--muted);">Tunjukkan QR ini &amp; KTM Anda ke petugas di Meja Sirkulasi.</div>
              </div>
            </div>
          `;
        }).join('')}
      </div>
    `;

    claimsContainer.querySelectorAll('.btn-toggle-claim-qr').forEach((btn) => {
      btn.addEventListener('click', () => {
        const panel = document.getElementById(btn.dataset.qrTarget);
        if (!panel) return;
        const isHidden = panel.style.display === 'none' || !panel.style.display;
        panel.style.display = isHidden ? 'block' : 'none';
        btn.textContent = isHidden ? 'Sembunyikan QR' : 'Tampilkan QR';
      });
    });
  } catch (err) {
    if (requestId !== getActiveModalRequestId()) return;
    claimsContainer.innerHTML = `
      <div style="color:var(--red); font-size:0.86rem; font-weight:600; padding:14px; background:rgba(239,68,68,0.1); border:1px solid rgba(239,68,68,0.2); border-radius:8px;">
        ${escapeHtml(err.message || 'Gagal memuat daftar kupon.')}
      </div>
    `;
  }
}
