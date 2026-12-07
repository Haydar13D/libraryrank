/* Header auth dropdown, wallet hydration, guide/profile/claims triggers, and Ctrl+K shortcut */

import { formatIndoDateShort, getAuthUser } from '@app/utils';

export async function hydrateAuthWallet() {
  const auth = getAuthUser();
  if (!auth.isAuthenticated || !auth.memberId) return;

  try {
    const res = await fetch(`/api/member/${encodeURIComponent(auth.memberId)}/`);
    if (!res.ok) {
      window.__librankWalletFailed = true;
      window.dispatchEvent(new CustomEvent('librank:walletfailed'));
      return;
    }
    const data = await res.json();
    const totalXP = data.total_p !== undefined ? Number(data.total_p) : 0;
    const spendableXP = data.available_p !== undefined ? Number(data.available_p) : totalXP;

    const saldoHeader = document.getElementById('headerSaldoVal');
    if (saldoHeader) saldoHeader.textContent = `${spendableXP.toLocaleString()} XP`;

    const lbVal = document.getElementById('walletLeaderboardVal');
    if (lbVal) lbVal.textContent = `${totalXP.toLocaleString()} XP`;

    const spVal = document.getElementById('walletSpendableVal');
    if (spVal) spVal.textContent = `${spendableXP.toLocaleString()} XP`;

    const metaEl = document.getElementById('walletUserMeta');
    if (metaEl) {
      const faculty = data.faculty || data.department || '';
      metaEl.textContent = faculty ? `${auth.memberId} · ${faculty}` : auth.memberId;
    }

    const lbNote = document.getElementById('walletLeaderboardNote');
    if (lbNote && data.leaderboard_reset_date) {
      lbNote.textContent = `Aktif sejak ${formatIndoDateShort(data.leaderboard_reset_date)}`;
    }

    const spNote = document.getElementById('walletSpendableNote');
    if (spNote && data.wallet_reset_date) {
      const prefix = data.wallet_reset_mode === 'never' ? 'Akumulasi sejak' : 'Aktif sejak';
      spNote.textContent = `${prefix} ${formatIndoDateShort(data.wallet_reset_date)}`;
    }

    const walletClaimsCount = document.getElementById('walletClaimsCount');
    if (walletClaimsCount && data.coupon_count !== undefined) {
      const cnt = Number(data.coupon_count) || 0;
      walletClaimsCount.textContent = cnt > 0 ? ` (${cnt})` : '';
    }

    const walletPayload = {
      spendableXP,
      totalXP,
      rewards: Array.isArray(data.rewards) ? data.rewards : [],
    };
    window.__librankWalletFailed = false;
    window.__librankWallet = walletPayload;
    window.dispatchEvent(new CustomEvent('librank:walletloaded', { detail: walletPayload }));
  } catch {
    window.__librankWalletFailed = true;
    window.dispatchEvent(new CustomEvent('librank:walletfailed'));
  }
}

export function initHeader({ onOpenGuide, onOpenProfile, onOpenClaims }) {
  document.getElementById('btnPanduan')?.addEventListener('click', (e) => {
    e.preventDefault();
    onOpenGuide?.();
  });

  const authDropdown = document.getElementById('authDropdown');
  const authTrigger = document.getElementById('authDropdownTrigger');
  const closeAuthDropdown = () => {
    authDropdown?.classList.remove('open');
    authTrigger?.setAttribute('aria-expanded', 'false');
  };

  authTrigger?.addEventListener('click', (e) => {
    e.stopPropagation();
    const isOpen = authDropdown.classList.toggle('open');
    authTrigger.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
  });

  document.addEventListener('click', (e) => {
    if (authDropdown && !authDropdown.contains(e.target)) closeAuthDropdown();
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeAuthDropdown();
  });

  const handleProfile = (e) => {
    e.preventDefault();
    closeAuthDropdown();
    const auth = getAuthUser();
    if (auth.memberId) {
      onOpenProfile?.(auth.memberId, auth.role || 'student');
    }
  };
  document.getElementById('btnMyProfile')?.addEventListener('click', handleProfile);
  document.getElementById('headerSaldoPill')?.addEventListener('click', handleProfile);

  const handleClaims = (e) => {
    e.preventDefault();
    closeAuthDropdown();
    onOpenClaims?.();
  };
  document.getElementById('btnMyClaims')?.addEventListener('click', handleClaims);
  document.getElementById('btnWalletClaims')?.addEventListener('click', handleClaims);

  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      const searchEl = document.getElementById('searchInput');
      if (searchEl) {
        e.preventDefault();
        searchEl.focus();
        searchEl.select();
      }
    }
  });

  hydrateAuthWallet();
}
