/* Seminar & Academic Portal ES module controller */

import { ICONS } from '@app/icons';
import { showToast } from '@app/toast';
import { escapeHtml, getAuthUser, getCsrfToken, getInitials } from '@app/utils';

let loadedSeminarsList = [];
let currentModeFilter = 'all';
let currentSearchQuery = '';
let currentMemberInfo = null;

const CATEGORY_CONFIG = {
  seminar: {
    bg: 'rgba(59,130,246,0.1)',
    color: '#2563eb',
    label: 'SEMINAR',
    icon: '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"></path><circle cx="9" cy="7" r="4"></circle><path d="M23 21v-2a4 4 0 0 0-3-3.87"></path><path d="M16 3.13a4 4 0 0 1 0 7.75"></path>',
  },
  workshop: {
    bg: 'rgba(139,92,246,0.1)',
    color: '#7c3aed',
    label: 'WORKSHOP',
    icon: '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"></path>',
  },
  training: {
    bg: 'rgba(245,158,11,0.1)',
    color: '#d97706',
    label: 'PELATIHAN',
    icon: '<circle cx="12" cy="8" r="7"></circle><polyline points="8.21 13.89 7 23 12 20 17 23 15.79 13.88"></polyline>',
  },
  webinar: {
    bg: 'rgba(6,182,212,0.1)',
    color: '#0891b2',
    label: 'WEBINAR',
    icon: '<polygon points="23 7 16 12 23 17 23 7"></polygon><rect x="1" y="5" width="15" height="14" rx="2" ry="2"></rect>',
  },
  book_review: {
    bg: 'rgba(236,72,153,0.1)',
    color: '#db2777',
    label: 'BEDAH BUKU',
    icon: '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"></path><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"></path>',
  },
  other: {
    bg: 'rgba(107,114,128,0.1)',
    color: '#4b5563',
    label: 'ACARA',
    icon: '<circle cx="12" cy="12" r="10"></circle><line x1="12" y1="8" x2="12" y2="12"></line><line x1="12" y1="16" x2="12.01" y2="16"></line>',
  },
};

function filterSeminarMode(mode) {
  currentModeFilter = mode;
  document.querySelectorAll('#seminarModeFilters .sem-filter-btn').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.mode === mode);
  });
  applyFiltersAndRender();
}

function applyFiltersAndRender() {
  let filtered = [...loadedSeminarsList];

  if (currentModeFilter === 'my') {
    filtered = filtered.filter((s) => s.reg_status && s.reg_status !== 'not_registered');
  } else if (currentModeFilter !== 'all') {
    filtered = filtered.filter((s) => s.event_mode === currentModeFilter);
  }

  if (currentSearchQuery) {
    filtered = filtered.filter((s) => {
      const fields = [s.title, s.speaker, s.location, s.category_display || s.category];
      return fields.some((val) => (val || '').toLowerCase().includes(currentSearchQuery));
    });
  }

  renderSeminarCards(filtered);
}

function updateMemberBanner(member, seminars) {
  const banner = document.getElementById('semMemberBanner');
  const myFilterBtn = document.getElementById('btnFilterMySeminars');
  if (!banner) return;

  if (!member || !member.member_id) {
    banner.style.display = 'none';
    if (myFilterBtn) myFilterBtn.style.display = 'none';
    if (currentModeFilter === 'my') filterSeminarMode('all');
    return;
  }

  const registeredCount = seminars.filter((s) => s.reg_status === 'registered').length;
  const attendedCount = seminars.filter((s) => s.reg_status === 'attended').length;

  const nameEl = document.getElementById('semMemberName');
  const subEl = document.getElementById('semMemberSub');
  const avatarEl = document.getElementById('semMemberAvatar');
  const regCountEl = document.getElementById('semStatRegCount');
  const attendCountEl = document.getElementById('semStatAttendCount');

  if (nameEl) nameEl.textContent = member.name || member.member_id;
  if (subEl) subEl.textContent = `${member.faculty || 'Civitas UMS'} • NIM: ${member.member_id}`;
  if (avatarEl) avatarEl.textContent = getInitials(member.name || member.member_id);
  if (regCountEl) regCountEl.textContent = registeredCount;
  if (attendCountEl) attendCountEl.textContent = attendedCount;

  banner.style.display = 'flex';
  if (myFilterBtn) {
    myFilterBtn.style.display = 'inline-flex';
    myFilterBtn.innerHTML = `${ICONS.user(13)} Acara Saya (${registeredCount + attendedCount})`;
  }
}

function renderSeminarCards(seminars) {
  const container = document.getElementById('seminarContainer');
  if (!container) return;

  if (!seminars.length) {
    const filterLabels = {
      offline: 'kategori Tatap Muka (Offline)',
      online: 'kategori Daring (Online / Zoom)',
      hybrid: 'kategori Hybrid',
      my: 'daftar yang telah Anda daftarkan',
    };
    const filterDesc = filterLabels[currentModeFilter] || 'pencarian atau filter saat ini';

    container.innerHTML = `
      <div style="grid-column: 1/-1; text-align: center; padding: 56px 20px; background: var(--surface); border-radius: var(--radius-lg); border: 1px dashed var(--border);">
        <div style="width: 48px; height: 48px; margin: 0 auto 12px; border-radius: 50%; background: var(--surface2); display: flex; align-items: center; justify-content: center; color: var(--muted);">
          ${ICONS.calendar(22)}
        </div>
        <h4 style="color: var(--text); font-size: 1rem; font-weight: 700; margin-bottom: 4px;">Tidak Ada Kegiatan Ditemukan</h4>
        <p style="color: var(--muted); font-size: 0.82rem; max-width: 360px; margin: 0 auto;">Belum ada jadwal acara untuk ${filterDesc}.</p>
      </div>
    `;
    return;
  }

  container.innerHTML = seminars.map((sem) => {
    const cat = CATEGORY_CONFIG[sem.category] || CATEGORY_CONFIG.seminar;
    const catBadge = `<span class="sem-pill" style="background:${cat.bg}; color:${cat.color};"><svg class="svg-icon" width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">${cat.icon}</svg>${escapeHtml(sem.category_display || cat.label)}</span>`;

    let modeBadge = `<span class="sem-pill" style="background:rgba(16,185,129,0.1); color:var(--green);">${ICONS.mapPin(11)}TATAP MUKA</span>`;
    if (sem.event_mode === 'online') {
      modeBadge = `<span class="sem-pill" style="background:rgba(6,182,212,0.1); color:#0891b2;">${ICONS.video(11)}DARING</span>`;
    } else if (sem.event_mode === 'hybrid') {
      modeBadge = `<span class="sem-pill" style="background:rgba(139,92,246,0.1); color:#7c3aed;">${ICONS.globe(11)}HYBRID</span>`;
    }

    let statusBadge = '';
    let actionBtnHtml = '';
    let cardClass = 'sem-card';
    const safeTitle = escapeHtml(sem.title || '');

    if (sem.reg_status === 'attended') {
      cardClass += ' is-attended';
      statusBadge = `<span class="sem-pill" style="background:rgba(16,185,129,0.12); color:var(--green);"><span class="live-dot" style="background:var(--green); display:inline-block;"></span>HADIR</span>`;
      actionBtnHtml = sem.has_certificate && sem.certificate_url
        ? `<a href="${escapeHtml(sem.certificate_url)}" target="_blank" download class="sem-btn-cert">${ICONS.download(15)} Unduh E-Sertifikat (PDF)</a>`
        : `<div class="sem-btn-disabled" style="color: var(--green); border-color: rgba(16,185,129,0.3);">✓ Kehadiran Berhasil Dikonfirmasi (+${sem.points_attend} XP)</div>`;
    } else if (sem.reg_status === 'registered') {
      cardClass += ' is-registered';
      statusBadge = `<span class="sem-pill" style="background:rgba(47,49,133,0.1); color:var(--primary);">${ICONS.check(11)}TERDAFTAR</span>`;
      actionBtnHtml = sem.claim_code_active
        ? `<button type="button" class="sem-btn-primary" style="background: #10b981;" data-action="open-claim" data-sem-id="${escapeHtml(String(sem.id))}" data-sem-title="${safeTitle}" data-points="${escapeHtml(String(sem.points_attend))}">${ICONS.check(14)} Klaim Kehadiran (+${sem.points_attend} XP)</button>`
        : `<div class="sem-btn-disabled">Terdaftar • Klaim Dibuka Saat Acara</div>`;
    } else if (sem.is_upcoming) {
      statusBadge = `<span class="sem-pill" style="background:var(--surface2); color:var(--muted);">SEGERA HADIR</span>`;
      actionBtnHtml = `<div class="sem-btn-disabled">Pendaftaran Belum Dibuka</div>`;
    } else if (sem.is_closed) {
      statusBadge = `<span class="sem-pill" style="background:rgba(239,68,68,0.08); color:var(--red);">DITUTUP</span>`;
      actionBtnHtml = `<div class="sem-btn-disabled">Pendaftaran Ditutup</div>`;
    } else {
      statusBadge = `<span class="sem-pill" style="background:rgba(16,185,129,0.08); color:var(--green);"><span class="live-dot" style="background:var(--green); display:inline-block;"></span>BUKA</span>`;
      actionBtnHtml = `<button type="button" class="sem-btn-primary" data-action="open-reg" data-sem-id="${escapeHtml(String(sem.id))}" data-sem-title="${safeTitle}">Daftar Acara (+${sem.points_register} XP)</button>`;
    }

    const posterHtml = sem.image_url ? `
      <div class="sem-poster-wrap">
        <img src="${escapeHtml(sem.image_url)}" alt="${safeTitle}" class="sem-poster-img" loading="lazy">
      </div>
    ` : `
      <div class="sem-poster-wrap">
        <div class="sem-poster-placeholder">
          ${ICONS.book(28)}
          <span>${escapeHtml(sem.category_display || 'SEMINAR PERPUSTAKAAN')}</span>
        </div>
      </div>
    `;

    let zoomAreaHtml = '';
    if (sem.event_mode === 'online' || sem.event_mode === 'hybrid') {
      if (sem.reg_status === 'registered' || sem.reg_status === 'attended') {
        if (sem.meeting_url) {
          zoomAreaHtml = `
            <a href="${escapeHtml(sem.meeting_url)}" target="_blank" rel="noopener noreferrer" class="sem-btn-zoom">
              ${ICONS.video(14)}
              Masuk Zoom Meeting (Terbuka)
            </a>
          `;
        }
      } else {
        zoomAreaHtml = `
          <div style="display: flex; align-items: center; gap: 6px; font-size: 0.72rem; color: var(--muted); background: var(--surface2); padding: 6px 10px; border-radius: var(--radius-sm); border: 1px dashed var(--border); margin-bottom: 8px;">
            ${ICONS.lock(13)}
            <span>Link Zoom &amp; Passcode terbuka setelah Anda mendaftar.</span>
          </div>
        `;
      }
    }

    let locationMeta = `
      <div class="sem-meta-item">
        ${ICONS.mapPin(14)}
        <span><strong>Lokasi:</strong> ${escapeHtml(sem.location || 'Ruang Seminar Perpustakaan UMS')}</span>
      </div>
    `;
    if (sem.event_mode === 'online') {
      locationMeta = `
        <div class="sem-meta-item is-online">
          ${ICONS.video(14)}
          <span>Daring via Zoom / Virtual Room</span>
        </div>
      `;
    } else if (sem.event_mode === 'hybrid') {
      locationMeta = `
        <div class="sem-meta-item">
          ${ICONS.mapPin(14)}
          <span><strong>Lokasi:</strong> ${escapeHtml(sem.location || 'Ruang Seminar')} <span style="color:#7c3aed; font-weight:700;">(+ Zoom)</span></span>
        </div>
      `;
    }

    return `
      <div class="${cardClass}">
        ${posterHtml}
        <div class="sem-card-content">
          <div class="sem-card-body">
            <div class="sem-badge-row">
              <div class="sem-badges-left">
                ${catBadge}
                ${modeBadge}
                ${statusBadge}
              </div>
              <span class="sem-pill-xp">
                ${ICONS.star(11)}
                +${sem.points_attend} XP
              </span>
            </div>

            <h3 class="sem-card-title">${safeTitle}</h3>

            <div class="sem-meta-list">
              <div class="sem-meta-item">
                ${ICONS.user(13)}
                <span><strong>Narasumber:</strong> ${escapeHtml(sem.speaker || '-')}</span>
              </div>
              <div class="sem-meta-item">
                ${ICONS.calendar(13)}
                <span><strong>Waktu:</strong> ${escapeHtml(sem.date_formatted || '')}</span>
              </div>
              ${locationMeta}
            </div>

            ${sem.description ? `<p class="sem-card-desc">${escapeHtml(sem.description)}</p>` : ''}
          </div>

          <div class="sem-card-footer">
            ${zoomAreaHtml}
            ${actionBtnHtml}
          </div>
        </div>
      </div>
    `;
  }).join('');
}

async function loadSeminars() {
  const nimInput = document.getElementById('nimInput');
  const nim = nimInput ? nimInput.value.trim() : '';

  if (nim) {
    localStorage.setItem('seminar_nim', nim);
  }

  const container = document.getElementById('seminarContainer');
  if (container) {
    container.innerHTML = `
      <div style="grid-column: 1/-1; text-align: center; padding: 48px 20px; color: var(--muted);">
        <div class="lb-skeleton" style="margin: 0 auto 12px; width: 44px; height: 44px; border-radius: 50%;"></div>
        <div style="font-weight: 600; font-size: 0.9rem; color: var(--text);">Memuat agenda kegiatan &amp; seminar...</div>
        <div style="font-size: 0.78rem; margin-top: 4px;">Menghubungkan ke sistem perpustakaan</div>
      </div>
    `;
  }

  try {
    const url = nim ? `/api/seminar/list/?member_id=${encodeURIComponent(nim)}` : '/api/seminar/list/';
    const res = await fetch(url);
    const data = await res.json();

    if (data.success) {
      loadedSeminarsList = data.seminars || [];
      currentMemberInfo = data.member || null;
      updateMemberBanner(currentMemberInfo, loadedSeminarsList);
      applyFiltersAndRender();
    } else if (container) {
      container.innerHTML = `
        <div style="grid-column: 1/-1; text-align: center; padding: 40px; color: var(--red); background: var(--surface); border-radius: var(--radius-lg); border: 1px solid var(--border);">
          <h4 style="margin-bottom: 4px;">Gagal memuat agenda kegiatan</h4>
          <p style="font-size: 0.82rem; color: var(--muted);">${escapeHtml(data.error || 'Terjadi kesalahan')}</p>
        </div>
      `;
    }
  } catch (err) {
    console.error('Error loading seminars:', err);
    if (container) {
      container.innerHTML = `
        <div style="grid-column: 1/-1; text-align: center; padding: 40px; color: var(--red); background: var(--surface); border-radius: var(--radius-lg); border: 1px solid var(--border);">
          <h4 style="margin-bottom: 4px;">Kesalahan Jaringan</h4>
          <p style="font-size: 0.82rem; color: var(--muted);">Tidak dapat terhubung ke server. Silakan coba sesaat lagi.</p>
        </div>
      `;
    }
  }
}

function clearMemberNim() {
  localStorage.removeItem('seminar_nim');
  const nimInput = document.getElementById('nimInput');
  if (nimInput) nimInput.value = '';
  loadSeminars();
}

async function lookupKohaEmail(nim) {
  const regEmail = document.getElementById('regEmail');
  if (!regEmail || !nim) return;
  try {
    const res = await fetch(`/api/member/${encodeURIComponent(nim)}/`);
    const data = await res.json();
    regEmail.value = (data && data.email) ? data.email : `${nim.toLowerCase()}@student.ums.ac.id`;
  } catch {
    regEmail.value = `${nim.toLowerCase()}@student.ums.ac.id`;
  }
}

function openRegModal(seminarId, seminarTitle) {
  const overlay = document.getElementById('seminarRegOverlay');
  const titleEl = document.getElementById('regModalSeminarTitle');
  const idEl = document.getElementById('regSeminarId');
  const regNim = document.getElementById('regNim');
  const regEmail = document.getElementById('regEmail');

  if (idEl) idEl.value = seminarId;
  if (titleEl) titleEl.textContent = seminarTitle;

  const checkNim = (document.getElementById('nimInput')?.value || localStorage.getItem('seminar_nim') || '').trim();
  if (checkNim && regNim) {
    regNim.value = checkNim;
    if (currentMemberInfo && currentMemberInfo.member_id?.toUpperCase() === checkNim.toUpperCase() && currentMemberInfo.email) {
      if (regEmail) regEmail.value = currentMemberInfo.email;
    } else {
      lookupKohaEmail(checkNim);
    }
  } else if (regEmail) {
    regEmail.value = '';
  }

  overlay?.classList.add('open');
}

function closeRegModal() {
  document.getElementById('seminarRegOverlay')?.classList.remove('open');
}

function openQuickClaimModal(seminarId, seminarTitle, points) {
  const overlay = document.getElementById('seminarClaimOverlay');
  const titleEl = document.getElementById('claimModalSeminarTitle');
  const idEl = document.getElementById('quickClaimSeminarId');
  const nimEl = document.getElementById('quickClaimNim');
  const codeEl = document.getElementById('quickClaimCode');
  const btnTextEl = document.getElementById('quickClaimBtnText');

  if (idEl) idEl.value = seminarId;
  if (titleEl) titleEl.textContent = seminarTitle;
  if (btnTextEl) btnTextEl.textContent = `Klaim Kehadiran (+${points || 15} XP)`;

  const activeNim = (document.getElementById('nimInput')?.value || localStorage.getItem('seminar_nim') || '').trim();
  if (nimEl) nimEl.value = activeNim;
  if (codeEl) {
    codeEl.value = '';
    setTimeout(() => codeEl.focus(), 150);
  }

  overlay?.classList.add('open');
}

function closeClaimModal() {
  document.getElementById('seminarClaimOverlay')?.classList.remove('open');
}

async function submitQuickClaim(e) {
  e.preventDefault();
  const btn = document.getElementById('btnSubmitQuickClaim');
  const origText = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = 'Memproses klaim...';

  const memberId = document.getElementById('quickClaimNim').value.trim();
  const seminarId = document.getElementById('quickClaimSeminarId').value;
  const claimCode = document.getElementById('quickClaimCode').value.trim();

  if (!memberId || !seminarId || !claimCode) {
    showToast(ICONS.alertCircle(20, 'var(--gold)'), 'Semua kolom wajib diisi.', 3000);
    btn.disabled = false;
    btn.innerHTML = origText;
    return;
  }

  try {
    const res = await fetch('/api/seminar/claim/', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': getCsrfToken(),
      },
      body: JSON.stringify({ member_id: memberId, seminar_id: seminarId, claim_code: claimCode }),
    });
    const data = await res.json();

    if (data.success) {
      const msg = data.certificate_url ? `${data.message} E-Sertifikat PDF siap diunduh!` : data.message;
      showToast(ICONS.gift(20, 'var(--green)'), msg, 6000);
      closeClaimModal();

      const nimInput = document.getElementById('nimInput');
      if (nimInput) nimInput.value = memberId;
      localStorage.setItem('seminar_nim', memberId);
      await loadSeminars();
    } else {
      showToast(ICONS.closeCircle(20, 'var(--red)'), data.error || 'Gagal mengklaim kehadiran.', 4000);
    }
  } catch (err) {
    console.error(err);
    showToast(ICONS.closeCircle(20, 'var(--red)'), 'Terjadi kesalahan jaringan.', 3000);
  } finally {
    btn.disabled = false;
    btn.innerHTML = origText;
  }
}

async function submitSeminarRegistration(e) {
  e.preventDefault();
  const btn = e.target.querySelector('button[type="submit"]');
  const origText = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = 'Mendaftarkan...';

  const memberId = document.getElementById('regNim').value.trim();
  const email = document.getElementById('regEmail').value.trim();
  const seminarId = document.getElementById('regSeminarId').value;

  try {
    const res = await fetch('/api/seminar/register/', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': getCsrfToken(),
      },
      body: JSON.stringify({ member_id: memberId, email, seminar_id: seminarId }),
    });
    const data = await res.json();

    if (data.success) {
      showToast(ICONS.checkCircle(20, 'var(--green)'), data.message, 4500);
      closeRegModal();
      const nimInput = document.getElementById('nimInput');
      if (nimInput) nimInput.value = memberId;
      localStorage.setItem('seminar_nim', memberId);
      loadSeminars();
    } else {
      showToast(ICONS.closeCircle(20, 'var(--red)'), data.error || 'Gagal mendaftar.', 4000);
    }
  } catch (err) {
    console.error(err);
    showToast(ICONS.closeCircle(20, 'var(--red)'), 'Terjadi kesalahan jaringan.', 3000);
  } finally {
    btn.disabled = false;
    btn.innerHTML = origText;
  }
}

function bindEvents() {
  document.getElementById('semNimForm')?.addEventListener('submit', (e) => {
    e.preventDefault();
    loadSeminars();
  });
  document.getElementById('btnCheckStatus')?.addEventListener('click', loadSeminars);
  document.getElementById('semClearNimBtn')?.addEventListener('click', clearMemberNim);

  document.getElementById('seminarModeFilters')?.addEventListener('click', (e) => {
    const btn = e.target.closest('.sem-filter-btn[data-mode]');
    if (btn) filterSeminarMode(btn.dataset.mode);
  });

  document.getElementById('semSearchInput')?.addEventListener('input', (e) => {
    currentSearchQuery = (e.target.value || '').trim().toLowerCase();
    applyFiltersAndRender();
  });

  document.getElementById('seminarContainer')?.addEventListener('click', (e) => {
    const regBtn = e.target.closest('[data-action="open-reg"]');
    if (regBtn) {
      openRegModal(regBtn.dataset.semId, regBtn.dataset.semTitle);
      return;
    }
    const claimBtn = e.target.closest('[data-action="open-claim"]');
    if (claimBtn) {
      openQuickClaimModal(claimBtn.dataset.semId, claimBtn.dataset.semTitle, claimBtn.dataset.points);
    }
  });

  document.getElementById('btnCloseRegModal')?.addEventListener('click', closeRegModal);
  document.getElementById('btnCloseClaimModal')?.addEventListener('click', closeClaimModal);
  document.getElementById('seminarRegOverlay')?.addEventListener('click', (e) => {
    if (e.target === e.currentTarget) closeRegModal();
  });
  document.getElementById('seminarClaimOverlay')?.addEventListener('click', (e) => {
    if (e.target === e.currentTarget) closeClaimModal();
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      closeRegModal();
      closeClaimModal();
    }
  });

  document.getElementById('seminarRegForm')?.addEventListener('submit', submitSeminarRegistration);
  document.getElementById('quickClaimForm')?.addEventListener('submit', submitQuickClaim);

  const regNim = document.getElementById('regNim');
  if (regNim) {
    let debounceTimer = null;
    regNim.addEventListener('input', () => {
      clearTimeout(debounceTimer);
      const val = regNim.value.trim();
      if (!val) return;
      debounceTimer = setTimeout(() => lookupKohaEmail(val), 400);
    });
  }
}

document.addEventListener('DOMContentLoaded', () => {
  const nimInput = document.getElementById('nimInput');
  const savedNim = localStorage.getItem('seminar_nim');
  const auth = getAuthUser();

  if (nimInput) {
    if (savedNim) {
      nimInput.value = savedNim;
    } else if (auth.isAuthenticated && auth.memberId) {
      nimInput.value = auth.memberId;
    }
  }

  bindEvents();
  loadSeminars();
});
