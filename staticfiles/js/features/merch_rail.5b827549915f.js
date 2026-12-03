/* Left-rail Quick Merch items & Merchandise Catalog carousel controls */

export function initMerchRail({ onSelectReward }) {
  document.querySelectorAll('.merch-slide, .arena-merch-item').forEach((slide) => {
    slide.addEventListener('click', () => {
      onSelectReward?.(
        Number(slide.dataset.id),
        slide.dataset.name || '',
        Number(slide.dataset.cost) || 0,
        Number(slide.dataset.stock) || 0,
      );
    });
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
