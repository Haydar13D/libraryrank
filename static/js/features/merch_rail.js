/* Left-rail Quick Merch items (filtered by spendable XP when logged in) & Carousel controls */

import { openMerchCatalogModal } from '@app/redeem';
import { escapeHtml } from '@app/utils';

function renderQuickMerchForWallet(listEl, spendableXP, rewards) {
  if (!listEl) return;

  const inStock = (rewards || []).filter((r) => Number(r.stock) > 0);
  const affordable = inStock.filter((r) => Number(r.points_cost) <= spendableXP);

  if (!affordable.length) {
    const cheapest = inStock[0];
    const hint = cheapest
      ? ` Butuh ${Math.max(1, Number(cheapest.points_cost) - spendableXP).toLocaleString()} XP lagi untuk ${escapeHtml(cheapest.name)} (${Number(cheapest.points_cost).toLocaleString()} XP).`
      : '';
    listEl.innerHTML = `<div class="arena-merch-empty">Saldo Belanja kamu (${spendableXP.toLocaleString()} XP) belum cukup untuk ditukar sekarang.${hint}</div>`;
    return;
  }

  listEl.innerHTML = affordable.slice(0, 3).map((r) => {
    const nameSafe = escapeHtml(r.name || '');
    const cost = Number(r.points_cost) || 0;
    const stock = Number(r.stock) || 0;
    return `
      <button type="button" class="arena-merch-item" data-id="${Number(r.id)}" data-name="${nameSafe}"
        data-cost="${cost}" data-stock="${stock}">
        <span class="arena-merch-item-left">
          <span class="arena-merch-name">${nameSafe}</span>
          <span class="arena-merch-stock">Stok ${stock} tersisa</span>
        </span>
        <span class="arena-merch-price">${cost.toLocaleString()} XP</span>
      </button>
    `;
  }).join('');
}

export function initMerchRail({ onSelectReward }) {
  const quickList = document.getElementById('quickMerchList');
  const handleItemClick = (e) => {
    const item = e.target.closest('.merch-slide, .arena-merch-item');
    if (!item) return;
    onSelectReward?.(
      Number(item.dataset.id),
      item.dataset.name || '',
      Number(item.dataset.cost) || 0,
      Number(item.dataset.stock) || 0,
    );
  };

  quickList?.addEventListener('click', handleItemClick);
  document.getElementById('merchCarouselTrack')?.addEventListener('click', handleItemClick);

  const openCatalog = (e) => {
    e.preventDefault();
    openMerchCatalogModal();
  };
  document.getElementById('btnWalletRedeem')?.addEventListener('click', openCatalog);
  document.querySelector('.arena-merch-all')?.addEventListener('click', openCatalog);

  const syncCatalogStock = (rewards) => {
    const track = document.getElementById('merchCarouselTrack');
    if (!track || !Array.isArray(rewards) || !rewards.length) return;
    const rewardMap = new Map(rewards.map((r) => [String(r.id), r]));
    track.querySelectorAll('.merch-slide').forEach((slide) => {
      const r = rewardMap.get(String(slide.dataset.id));
      if (!r) return;
      slide.dataset.stock = String(r.stock);
      slide.dataset.cost = String(r.points_cost);
      const stockEl = slide.querySelector('.merch-stock');
      if (stockEl) stockEl.textContent = `Tersedia: ${r.stock} unit`;
      const costEl = slide.querySelector('.merch-cost');
      if (costEl) costEl.textContent = `${Number(r.points_cost).toLocaleString()} XP`;
    });
  };

  window.addEventListener('librank:walletloaded', (e) => {
    const { spendableXP = 0, rewards = [] } = e.detail || {};
    renderQuickMerchForWallet(quickList, spendableXP, rewards);
    syncCatalogStock(rewards);
  });

  if (window.__librankWallet) {
    renderQuickMerchForWallet(
      quickList,
      window.__librankWallet.spendableXP ?? 0,
      window.__librankWallet.rewards || [],
    );
    syncCatalogStock(window.__librankWallet.rewards || []);
  } else if (window.__librankWalletFailed && quickList && quickList.querySelector('.arena-merch-empty')) {
    quickList.innerHTML = '<div class="arena-merch-empty">Gagal memeriksa saldo. Lihat semua pilihan di Katalog Merchandise di bawah.</div>';
  }

  window.addEventListener('librank:walletfailed', () => {
    if (quickList && quickList.querySelector('.arena-merch-empty')) {
      quickList.innerHTML = '<div class="arena-merch-empty">Gagal memeriksa saldo. Lihat semua pilihan di Katalog Merchandise di bawah.</div>';
    }
  });

  const merchTrack = document.getElementById('merchCarouselTrack');
  const btnPrev = document.getElementById('btnMerchPrev');
  const btnNext = document.getElementById('btnMerchNext');
  if (!merchTrack || !btnPrev || !btnNext) return;

  const updateMerchNav = () => {
    const maxScroll = merchTrack.scrollWidth - merchTrack.clientWidth;
    btnPrev.disabled = merchTrack.scrollLeft <= 2;
    btnNext.disabled = merchTrack.scrollLeft >= maxScroll - 2;
  };
  const scrollStep = () => Math.max(180, merchTrack.clientWidth * 0.85);

  btnPrev.addEventListener('click', () => {
    merchTrack.scrollBy({ left: -scrollStep(), behavior: 'smooth' });
  });
  btnNext.addEventListener('click', () => {
    merchTrack.scrollBy({ left: scrollStep(), behavior: 'smooth' });
  });
  merchTrack.addEventListener('scroll', updateMerchNav, { passive: true });
  window.addEventListener('resize', updateMerchNav);
  updateMerchNav();
}
