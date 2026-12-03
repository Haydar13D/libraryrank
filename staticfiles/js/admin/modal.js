/* Admin Detail & Confirm Modals (styled via static/css/admin/modal.css) */

document.addEventListener('DOMContentLoaded', () => {
  const CLOSE_SVG = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg>`;
  const WARN_SVG = `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"></path><line x1="12" y1="9" x2="12" y2="13"></line><line x1="12" y1="17" x2="12.01" y2="17"></line></svg>`;

  const modalHTML = `
    <div id="custom-detail-modal" class="adm-modal-overlay adm-modal-hidden" role="dialog" aria-modal="true">
      <div class="adm-modal-box">
        <div class="adm-modal-header">
          <h3 class="adm-modal-title" id="modal-title">Detail Klaim Hadiah</h3>
          <button type="button" id="modal-close-btn" class="adm-modal-close" aria-label="Tutup">${CLOSE_SVG}</button>
        </div>
        <div class="adm-modal-body">
          <div class="adm-modal-field">
            <p class="adm-modal-label">Kode Klaim</p>
            <p class="adm-modal-value adm-modal-value--mono" id="modal-code"></p>
          </div>
          <div class="adm-modal-field">
            <p class="adm-modal-label">Member</p>
            <p class="adm-modal-value" id="modal-member"></p>
          </div>
          <div class="adm-modal-field">
            <p class="adm-modal-label">Hadiah (Reward)</p>
            <p class="adm-modal-value adm-modal-value--accent" id="modal-reward"></p>
          </div>
          <div class="adm-modal-field">
            <p class="adm-modal-label">Waktu Pengajuan</p>
            <p class="adm-modal-value" id="modal-date"></p>
          </div>
        </div>
        <div class="adm-modal-footer">
          <button type="button" id="modal-cancel-btn" class="adm-modal-btn adm-modal-cancel">Tutup</button>
          <a id="modal-edit-btn" href="#" class="adm-modal-btn adm-modal-cta--primary">Edit Data</a>
        </div>
      </div>
    </div>

    <div id="custom-confirm-modal" class="adm-modal-overlay adm-modal-hidden" role="dialog" aria-modal="true" aria-labelledby="adm-confirm-title">
      <div class="adm-modal-box">
        <div class="adm-modal-confirm-body">
          <div id="adm-confirm-icon" class="adm-confirm-icon adm-confirm-icon--primary">${WARN_SVG}</div>
          <div class="adm-modal-confirm-copy">
            <h3 id="adm-confirm-title" class="adm-modal-title">Konfirmasi Tindakan</h3>
            <p id="adm-confirm-message" class="adm-modal-desc"></p>
          </div>
          <button type="button" id="adm-confirm-close" class="adm-modal-close" aria-label="Tutup">${CLOSE_SVG}</button>
        </div>
        <div class="adm-modal-footer">
          <button type="button" id="adm-confirm-cancel" class="adm-modal-btn adm-modal-cancel">Batal</button>
          <a id="adm-confirm-ok" href="#" class="adm-modal-btn adm-modal-cta--primary">Lanjutkan</a>
        </div>
      </div>
    </div>
  `;

  document.body.insertAdjacentHTML('beforeend', modalHTML);

  const detailModal = document.getElementById('custom-detail-modal');
  const closeDetail = () => detailModal.classList.add('adm-modal-hidden');
  document.getElementById('modal-close-btn').addEventListener('click', closeDetail);
  document.getElementById('modal-cancel-btn').addEventListener('click', closeDetail);
  detailModal.addEventListener('click', (e) => {
    if (e.target === detailModal) closeDetail();
  });

  const confirmModal = document.getElementById('custom-confirm-modal');
  const confirmTitle = document.getElementById('adm-confirm-title');
  const confirmMessage = document.getElementById('adm-confirm-message');
  const confirmIcon = document.getElementById('adm-confirm-icon');
  const confirmOk = document.getElementById('adm-confirm-ok');
  const closeConfirm = () => confirmModal.classList.add('adm-modal-hidden');

  document.getElementById('adm-confirm-close').addEventListener('click', closeConfirm);
  document.getElementById('adm-confirm-cancel').addEventListener('click', closeConfirm);
  confirmModal.addEventListener('click', (e) => {
    if (e.target === confirmModal) closeConfirm();
  });

  window.openAdminConfirmModal = ({ title, message, href, variant = 'primary', ctaLabel = 'Lanjutkan' }) => {
    const safeVariant = ['danger', 'warning', 'primary'].includes(variant) ? variant : 'primary';
    confirmTitle.textContent = title || 'Konfirmasi Tindakan';
    confirmMessage.textContent = message || '';
    confirmOk.setAttribute('href', href || '#');
    confirmOk.textContent = ctaLabel || 'Lanjutkan';

    confirmOk.classList.remove('adm-modal-cta--primary', 'adm-modal-cta--danger', 'adm-modal-cta--warning');
    confirmOk.classList.add(`adm-modal-cta--${safeVariant}`);

    confirmIcon.classList.remove('adm-confirm-icon--primary', 'adm-confirm-icon--danger', 'adm-confirm-icon--warning');
    confirmIcon.classList.add(`adm-confirm-icon--${safeVariant}`);

    confirmModal.classList.remove('adm-modal-hidden');
  };

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      closeDetail();
      closeConfirm();
    }
  });

  document.addEventListener('click', (e) => {
    const detailBtn = e.target.closest('.show-detail-modal-btn');
    if (detailBtn) {
      e.preventDefault();
      document.getElementById('modal-code').textContent = detailBtn.getAttribute('data-code');
      document.getElementById('modal-member').textContent = detailBtn.getAttribute('data-member');
      document.getElementById('modal-reward').textContent = detailBtn.getAttribute('data-reward');
      document.getElementById('modal-date').textContent = detailBtn.getAttribute('data-date');
      document.getElementById('modal-edit-btn').setAttribute('href', detailBtn.getAttribute('data-edit-url'));
      detailModal.classList.remove('adm-modal-hidden');
      return;
    }

    const confirmLink = e.target.closest('[data-confirm-message]');
    if (confirmLink) {
      e.preventDefault();
      window.openAdminConfirmModal({
        title: confirmLink.getAttribute('data-confirm-title') || 'Konfirmasi Tindakan',
        message: confirmLink.getAttribute('data-confirm-message') || '',
        href: confirmLink.getAttribute('href') || '#',
        variant: confirmLink.getAttribute('data-confirm-variant') || 'primary',
        ctaLabel: confirmLink.getAttribute('data-confirm-cta') || 'Lanjutkan',
      });
    }
  });
});
