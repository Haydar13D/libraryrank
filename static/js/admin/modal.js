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

    <div id="adm-progress-modal" class="adm-modal-overlay adm-modal-hidden" role="dialog" aria-modal="true" aria-labelledby="adm-progress-title">
      <div class="adm-modal-box adm-modal-box--progress">
        <div class="adm-modal-header">
          <h3 id="adm-progress-title" class="adm-modal-title">Memproses Tugas...</h3>
        </div>
        <div class="adm-progress-body">
          <div class="adm-progress-top">
            <span id="adm-progress-pct" class="adm-progress-pct">0%</span>
            <span id="adm-progress-count" class="adm-progress-count">0 / 0</span>
          </div>
          <div class="adm-progress-track">
            <div id="adm-progress-bar" class="adm-progress-bar"></div>
          </div>
          <div id="adm-progress-current" class="adm-progress-current">Menyiapkan proses...</div>
          <div class="adm-progress-stats">
            <div class="adm-progress-stat adm-progress-stat--ok">
              <span class="adm-progress-stat-label">Berhasil</span>
              <span id="adm-progress-ok-val" class="adm-progress-stat-val">0</span>
            </div>
            <div class="adm-progress-stat adm-progress-stat--skip">
              <span class="adm-progress-stat-label">Dilewati</span>
              <span id="adm-progress-skip-val" class="adm-progress-stat-val">0</span>
            </div>
            <div class="adm-progress-stat adm-progress-stat--fail">
              <span class="adm-progress-stat-label">Gagal</span>
              <span id="adm-progress-fail-val" class="adm-progress-stat-val">0</span>
            </div>
          </div>
          <div id="adm-progress-details" class="adm-progress-details adm-modal-hidden"></div>
        </div>
        <div class="adm-modal-footer">
          <button type="button" id="adm-progress-stop" class="adm-modal-btn adm-modal-cta--warning">Hentikan Sisa</button>
          <button type="button" id="adm-progress-done" class="adm-modal-btn adm-modal-cta--primary adm-modal-hidden">Selesai &amp; Muat Ulang</button>
        </div>
      </div>
    </div>
  `;

  document.body.insertAdjacentHTML('beforeend', modalHTML);

  const getCsrfToken = () => {
    const input = document.querySelector('input[name="csrfmiddlewaretoken"]');
    if (input && input.value) return input.value;
    const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : '';
  };

  const escapeHtml = (str) => String(str || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');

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

  const submitPostForm = (actionUrl) => {
    if (!actionUrl || actionUrl === '#') return;
    const form = document.createElement('form');
    form.method = 'POST';
    form.action = actionUrl;
    form.style.display = 'none';
    const csrfInput = document.createElement('input');
    csrfInput.type = 'hidden';
    csrfInput.name = 'csrfmiddlewaretoken';
    csrfInput.value = getCsrfToken();
    form.appendChild(csrfInput);
    document.body.appendChild(form);
    form.submit();
  };

  window.openAdminConfirmModal = ({ title, message, href, method = 'GET', variant = 'primary', ctaLabel = 'Lanjutkan', asyncJob = false }) => {
    const safeVariant = ['danger', 'warning', 'primary'].includes(variant) ? variant : 'primary';
    confirmTitle.textContent = title || 'Konfirmasi Tindakan';
    confirmMessage.textContent = message || '';
    confirmOk.setAttribute('href', href || '#');
    confirmOk.textContent = ctaLabel || 'Lanjutkan';
    confirmOk.dataset.asyncJob = asyncJob ? '1' : '';
    confirmOk.dataset.method = (method || 'GET').toUpperCase();

    confirmOk.classList.remove('adm-modal-cta--primary', 'adm-modal-cta--danger', 'adm-modal-cta--warning');
    confirmOk.classList.add(`adm-modal-cta--${safeVariant}`);

    confirmIcon.classList.remove('adm-confirm-icon--primary', 'adm-confirm-icon--danger', 'adm-confirm-icon--warning');
    confirmIcon.classList.add(`adm-confirm-icon--${safeVariant}`);

    confirmModal.classList.remove('adm-modal-hidden');
  };

  const progressModal = document.getElementById('adm-progress-modal');
  const progressTitleEl = document.getElementById('adm-progress-title');
  const progressPctEl = document.getElementById('adm-progress-pct');
  const progressCountEl = document.getElementById('adm-progress-count');
  const progressBarEl = document.getElementById('adm-progress-bar');
  const progressCurrentEl = document.getElementById('adm-progress-current');
  const progressOkEl = document.getElementById('adm-progress-ok-val');
  const progressSkipEl = document.getElementById('adm-progress-skip-val');
  const progressFailEl = document.getElementById('adm-progress-fail-val');
  const progressDetailsEl = document.getElementById('adm-progress-details');
  const progressStopBtn = document.getElementById('adm-progress-stop');
  const progressDoneBtn = document.getElementById('adm-progress-done');

  let activeJobId = null;
  let activeJobRedirect = '';
  let pollTimer = null;

  const stopPolling = () => {
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  };

  const renderJobProgress = (job) => {
    if (!job) return;
    activeJobRedirect = job.redirect_url || activeJobRedirect;
    progressTitleEl.textContent = job.title || 'Memproses Tugas...';

    const total = Number(job.total || 0);
    const processed = Number(job.processed || 0);
    const isFinished = job.status !== 'running';
    let pct = 0;
    if (total > 0) {
      pct = Math.min(100, Math.round((processed / total) * 100));
    } else if (isFinished) {
      pct = 100;
    }

    progressPctEl.textContent = `${pct}%`;
    progressCountEl.textContent = `${processed} / ${total}`;
    progressBarEl.style.width = `${pct}%`;
    progressBarEl.classList.remove('adm-progress-bar--done', 'adm-progress-bar--cancelled', 'adm-progress-bar--error');
    if (job.status === 'done') progressBarEl.classList.add('adm-progress-bar--done');
    else if (job.status === 'cancelled') progressBarEl.classList.add('adm-progress-bar--cancelled');
    else if (job.status === 'error') progressBarEl.classList.add('adm-progress-bar--error');

    progressOkEl.textContent = String(job.succeeded || 0);
    progressSkipEl.textContent = String(job.skipped || 0);
    progressFailEl.textContent = String(job.failed || 0);

    if (isFinished) {
      progressCurrentEl.textContent = job.message || 'Proses selesai.';
      progressStopBtn.classList.add('adm-modal-hidden');
      progressDoneBtn.classList.remove('adm-modal-hidden');

      const detailLines = [];
      if (Array.isArray(job.skipped_items) && job.skipped_items.length > 0) {
        const extraSkip = Number(job.skipped || 0) > job.skipped_items.length ? ' ...' : '';
        detailLines.push(`<div class="adm-progress-details-row"><strong>Dilewati:</strong> ${escapeHtml(job.skipped_items.join(', '))}${extraSkip}</div>`);
      }
      if (Array.isArray(job.failed_items) && job.failed_items.length > 0) {
        const extraFail = Number(job.failed || 0) > job.failed_items.length ? ' ...' : '';
        detailLines.push(`<div class="adm-progress-details-row"><strong>Gagal:</strong> ${escapeHtml(job.failed_items.join(', '))}${extraFail}</div>`);
      }
      if (detailLines.length > 0) {
        progressDetailsEl.innerHTML = detailLines.join('');
        progressDetailsEl.classList.remove('adm-modal-hidden');
      } else {
        progressDetailsEl.classList.add('adm-modal-hidden');
      }
      stopPolling();
    } else {
      if (job.message) {
        progressCurrentEl.textContent = job.message;
      } else if (job.current_item) {
        progressCurrentEl.innerHTML = `Sedang memproses: <code>${escapeHtml(job.current_item)}</code>`;
      } else {
        progressCurrentEl.textContent = 'Menyiapkan data...';
      }
    }
  };

  window.openAdminProgressModal = (jobId, initialTitle = 'Memproses Tugas...') => {
    stopPolling();
    activeJobId = jobId;
    activeJobRedirect = '';

    progressTitleEl.textContent = initialTitle;
    progressPctEl.textContent = '0%';
    progressCountEl.textContent = '0 / 0';
    progressBarEl.style.width = '0%';
    progressBarEl.classList.remove('adm-progress-bar--done', 'adm-progress-bar--cancelled', 'adm-progress-bar--error');
    progressCurrentEl.textContent = 'Menghubungkan ke server...';
    progressOkEl.textContent = '0';
    progressSkipEl.textContent = '0';
    progressFailEl.textContent = '0';
    progressDetailsEl.classList.add('adm-modal-hidden');
    progressDetailsEl.innerHTML = '';

    progressStopBtn.disabled = false;
    progressStopBtn.textContent = 'Hentikan Sisa';
    progressStopBtn.classList.remove('adm-modal-hidden');
    progressDoneBtn.classList.add('adm-modal-hidden');
    progressModal.classList.remove('adm-modal-hidden');

    const pollOnce = async () => {
      if (!activeJobId) return;
      try {
        const resp = await fetch(`/api/admin/jobs/${encodeURIComponent(activeJobId)}/`, {
          headers: { 'X-Requested-With': 'XMLHttpRequest' },
          credentials: 'same-origin',
        });
        if (!resp.ok) return;
        const data = await resp.json();
        if (data && data.success && data.job) {
          renderJobProgress(data.job);
        }
      } catch (err) {
        // Keep polling transiently across brief connection hiccups
      }
    };

    pollOnce();
    pollTimer = setInterval(pollOnce, 600);
  };

  progressStopBtn.addEventListener('click', async () => {
    if (!activeJobId) return;
    progressStopBtn.disabled = true;
    progressStopBtn.textContent = 'Menghentikan...';
    try {
      await fetch(`/api/admin/jobs/${encodeURIComponent(activeJobId)}/cancel/`, {
        method: 'POST',
        headers: {
          'X-Requested-With': 'XMLHttpRequest',
          'X-CSRFToken': getCsrfToken(),
        },
        credentials: 'same-origin',
      });
    } catch (err) {
      progressStopBtn.disabled = false;
      progressStopBtn.textContent = 'Hentikan Sisa';
    }
  });

  progressDoneBtn.addEventListener('click', () => {
    stopPolling();
    progressModal.classList.add('adm-modal-hidden');
    const target = activeJobRedirect || '';
    const current = window.location.pathname + window.location.search;
    if (target && target !== current) {
      window.location.assign(target);
    } else {
      window.location.reload();
    }
  });

  const startAsyncJobFetch = async (url, fetchOptions = {}, initialTitle = 'Memproses Tugas...') => {
    try {
      const headers = Object.assign({}, fetchOptions.headers || {}, {
        'X-Requested-With': 'XMLHttpRequest',
      });
      const resp = await fetch(url, Object.assign({}, fetchOptions, {
        headers,
        credentials: 'same-origin',
      }));
      const contentType = resp.headers.get('content-type') || '';
      if (contentType.includes('application/json')) {
        const data = await resp.json();
        if (resp.ok && data.success && data.job_id) {
          window.openAdminProgressModal(data.job_id, initialTitle);
          return true;
        }
        window.alert((data && data.error) || 'Gagal memulai proses.');
        return false;
      }
      if (resp.redirected && resp.url) {
        window.location.assign(resp.url);
        return false;
      }
      const html = await resp.text();
      if (html) {
        document.open();
        document.write(html);
        document.close();
      }
    } catch (err) {
      window.alert('Koneksi ke server terputus saat memulai proses.');
    }
    return false;
  };

  confirmOk.addEventListener('click', (e) => {
    const targetHref = confirmOk.getAttribute('href');
    const method = (confirmOk.dataset.method || 'GET').toUpperCase();
    if (confirmOk.dataset.asyncJob === '1') {
      e.preventDefault();
      const title = confirmTitle.textContent || 'Memproses Tugas...';
      closeConfirm();
      if (targetHref && targetHref !== '#') {
        const fetchOpts = { method };
        if (method === 'POST') {
          fetchOpts.headers = { 'X-CSRFToken': getCsrfToken() };
        }
        startAsyncJobFetch(targetHref, fetchOpts, title);
      }
      return;
    }
    if (method === 'POST') {
      e.preventDefault();
      closeConfirm();
      submitPostForm(targetHref);
    }
  });

  document.addEventListener('submit', (e) => {
    const form = e.target;
    if (!form || form.dataset.asyncSubmitting === '1') return;

    if (form.id === 'seminarupload_form') {
      const csvInput = form.querySelector('input[name="csv_file"]');
      const manualInput = form.querySelector('#id_manual_input');
      const hasCsvFile = !!(csvInput && csvInput.files && csvInput.files.length > 0);
      const hasManual = !!(manualInput && manualInput.value && manualInput.value.trim().length > 0);
      if (!hasCsvFile && !hasManual) return;
      if (typeof form.reportValidity === 'function' && !form.reportValidity()) return;

      e.preventDefault();
      const fd = new FormData(form);
      if (e.submitter && e.submitter.name) {
        fd.append(e.submitter.name, e.submitter.value || '1');
      }
      startAsyncJobFetch(form.getAttribute('action') || window.location.href, { method: 'POST', body: fd }, 'Memproses Upload Peserta...');
      return;
    }

    if (form.id === 'changelist-form') {
      const actionSelect = form.querySelector('select[name="action"]');
      const actionVal = actionSelect ? actionSelect.value : '';
      if (actionVal !== 'send_certificates_action' && actionVal !== 'generate_certificates_action') return;
      const checkedCount = form.querySelectorAll('input.action-select:checked').length;
      const selectAcross = form.querySelector('input[name="select_across"]')?.value === '1';
      if (checkedCount === 0 && !selectAcross) return;

      e.preventDefault();
      const fd = new FormData(form);
      if (e.submitter && e.submitter.name) {
        fd.append(e.submitter.name, e.submitter.value || '0');
      }
      const title = actionVal === 'send_certificates_action'
        ? 'Mengirim E-Sertifikat Terpilih...'
        : 'Generate Sertifikat PDF...';
      startAsyncJobFetch(form.getAttribute('action') || window.location.href, { method: 'POST', body: fd }, title);
    }
  });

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

    const postActionBtn = e.target.closest('[data-post-url]');
    if (postActionBtn) {
      e.preventDefault();
      submitPostForm(postActionBtn.getAttribute('data-post-url'));
      return;
    }

    const confirmLink = e.target.closest('[data-confirm-message]');
    if (confirmLink) {
      e.preventDefault();
      window.openAdminConfirmModal({
        title: confirmLink.getAttribute('data-confirm-title') || 'Konfirmasi Tindakan',
        message: confirmLink.getAttribute('data-confirm-message') || '',
        href: confirmLink.getAttribute('data-confirm-href') || confirmLink.getAttribute('href') || '#',
        method: confirmLink.getAttribute('data-confirm-method') || 'GET',
        variant: confirmLink.getAttribute('data-confirm-variant') || 'primary',
        ctaLabel: confirmLink.getAttribute('data-confirm-cta') || 'Lanjutkan',
        asyncJob: confirmLink.getAttribute('data-async-job') === '1',
      });
    }
  });
});
