/* Seminar & Academic Portal ES module controller */

import { ICONS } from '@app/icons';
import { showToast } from '@app/toast';
import { escapeHtml, getAuthUser, getCsrfToken, getInitials } from '@app/utils';

let loadedSeminarsList = [];
let currentModeFilter = 'all';
let currentSearchQuery = '';
let currentMemberInfo = null;
let isCurrentIdentityVerified = false;

const CATEGORY_LABELS = {
  seminar: 'Seminar',
  workshop: 'Workshop',
  training: 'Pelatihan',
  webinar: 'Webinar',
  book_review: 'Bedah Buku',
  other: 'Acara',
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

  const emailRow = document.getElementById('semMemberEmailRow');
  const emailText = document.getElementById('semMemberEmailText');
  const hasRegistrations = registeredCount + attendedCount > 0;
  if (emailRow && emailText) {
    if (isCurrentIdentityVerified && hasRegistrations) {
      emailText.textContent = member.email || 'Email belum diatur';
      emailRow.style.display = 'flex';
    } else {
      emailRow.style.display = 'none';
    }
  }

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
    const catLabel = sem.category_display || CATEGORY_LABELS[sem.category] || CATEGORY_LABELS.seminar;

    let modeLabel = 'Tatap Muka';
    if (sem.event_mode === 'online') {
      modeLabel = 'Daring';
    } else if (sem.event_mode === 'hybrid') {
      modeLabel = 'Hybrid';
    }

    let statusBadge = '';
    let actionBtnHtml = '';
    let materialBtnHtml = '';
    let cardClass = 'sem-card';
    const safeTitle = escapeHtml(sem.title || '');

    if (sem.reg_status === 'attended') {
      cardClass += ' is-attended';
      statusBadge = '<span class="sem-status-tag sem-status-tag--attended"><span class="live-dot" aria-hidden="true"></span>Hadir</span>';
      const certFilename = escapeHtml((sem.certificate_url || '').split('/').pop() || `Sertifikat_${sem.id}.pdf`);
      if (sem.has_certificate && sem.certificate_url) {
        actionBtnHtml = `<a href="${escapeHtml(sem.certificate_url)}" download="${certFilename}" data-action="download-cert" data-filename="${certFilename}" class="sem-btn-cert">${ICONS.download(15)} Unduh E-Sertifikat (PDF)</a>`;
      } else if (sem.has_certificate_file) {
        actionBtnHtml = `<button type="button" class="sem-btn-primary" data-action="open-verify" data-sem-title="${safeTitle}">${ICONS.lock(14)} Verifikasi Email untuk Unduh E-Sertifikat</button>`;
      } else {
        actionBtnHtml = `<div class="sem-btn-disabled sem-btn-disabled--attended">Kehadiran Terkonfirmasi (+${sem.points_attend} XP)</div>`;
      }

      if (sem.has_material) {
        const matButtons = [];
        if (sem.material_download_url) {
          matButtons.push(`<a href="${escapeHtml(sem.material_download_url)}" class="sem-btn-material">${ICONS.download(15)} Unduh Materi Seminar</a>`);
        }
        if (sem.material_url) {
          matButtons.push(`<a href="${escapeHtml(sem.material_url)}" target="_blank" rel="noopener noreferrer" class="sem-btn-material">${ICONS.globe(14)} Buka Link Materi</a>`);
        }
        if (sem.has_material_locked && !sem.has_certificate_file) {
          matButtons.push(`<button type="button" class="sem-btn-material" style="cursor: pointer;" data-action="open-verify" data-sem-title="${safeTitle}">${ICONS.lock(14)} Verifikasi Email untuk Akses Materi</button>`);
        }
        materialBtnHtml = matButtons.join('');
      }
    } else if (sem.reg_status === 'registered') {
      cardClass += ' is-registered';
      statusBadge = '<span class="sem-status-tag sem-status-tag--registered">Terdaftar</span>';
      actionBtnHtml = sem.claim_code_active
        ? `<button type="button" class="sem-btn-primary sem-btn-claim" data-action="open-claim" data-sem-id="${escapeHtml(String(sem.id))}" data-sem-title="${safeTitle}" data-points="${escapeHtml(String(sem.points_attend))}">${ICONS.check(14)} Klaim Kehadiran (+${sem.points_attend} XP)</button>`
        : `<div class="sem-btn-disabled">Terdaftar &middot; Klaim Dibuka Saat Acara</div>`;
    } else if (sem.is_upcoming) {
      statusBadge = '<span class="sem-status-tag sem-status-tag--upcoming">Segera</span>';
      actionBtnHtml = `<div class="sem-btn-disabled">Pendaftaran Belum Dibuka</div>`;
    } else if (sem.is_closed) {
      statusBadge = '<span class="sem-status-tag sem-status-tag--closed">Ditutup</span>';
      actionBtnHtml = `<div class="sem-btn-disabled">Pendaftaran Ditutup</div>`;
    } else if (sem.is_full) {
      statusBadge = '<span class="sem-status-tag sem-status-tag--closed">Kuota Penuh</span>';
      actionBtnHtml = `<div class="sem-btn-disabled">Kuota Peserta Penuh</div>`;
    } else {
      statusBadge = '<span class="sem-status-tag sem-status-tag--open"><span class="live-dot" aria-hidden="true"></span>Dibuka</span>';
      actionBtnHtml = `<button type="button" class="sem-btn-primary" data-action="open-reg" data-sem-id="${escapeHtml(String(sem.id))}" data-sem-title="${safeTitle}" data-points="${escapeHtml(String(sem.points_register))}">Daftar Acara (+${sem.points_register} XP)</button>`;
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
        } else if (sem.has_meeting_link_locked) {
          zoomAreaHtml = `
            <button type="button" class="sem-btn-zoom" style="cursor: pointer;" data-action="open-verify" data-sem-title="${safeTitle}">
              ${ICONS.lock(14)}
              Verifikasi Email untuk Akses Zoom
            </button>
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
              <div class="sem-card-taxonomy">
                <span>${escapeHtml(catLabel)}</span>
                <span class="sem-taxonomy-sep" aria-hidden="true">/</span>
                <span>${escapeHtml(modeLabel)}</span>
              </div>
              <div class="sem-card-right-meta">
                ${statusBadge}
                <span class="sem-xp-tag">+${sem.points_attend} XP</span>
              </div>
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
              ${Number(sem.max_participants || 0) > 0 ? `
                <div class="sem-meta-item">
                  ${ICONS.user(13)}
                  <span><strong>Kuota:</strong> ${sem.is_full ? `Penuh (${sem.max_participants} peserta)` : `Sisa ${sem.remaining_quota} dari ${sem.max_participants} kursi`}</span>
                </div>
              ` : ''}
            </div>

            ${sem.description ? `<p class="sem-card-desc">${escapeHtml(sem.description)}</p>` : ''}
          </div>

          <div class="sem-card-footer">
            ${zoomAreaHtml}
            ${actionBtnHtml}
            ${materialBtnHtml}
            <a href="${escapeHtml(sem.calendar_url || `/api/seminar/${sem.id}/calendar.ics`)}" download class="sem-btn-calendar">
              ${ICONS.calendar(13)}
              Simpan ke Kalender (.ics)
            </a>
          </div>
        </div>
      </div>
    `;
  }).join('');
}

let pendingDeepLinkClaimId = new URLSearchParams(window.location.search).get('klaim');

async function loadSeminars() {
  const nimInput = document.getElementById('nimInput');
  const nim = nimInput ? nimInput.value.trim() : '';

  if (nim) {
    localStorage.setItem('seminar_nim', nim);
  } else {
    localStorage.removeItem('seminar_nim');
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
      isCurrentIdentityVerified = Boolean(data.identity_verified);
      const notFoundHint = document.getElementById('semNimNotFoundHint');
      if (notFoundHint) {
        notFoundHint.style.display = (nim && data.member_found === false) ? 'block' : 'none';
      }
      updateMemberBanner(currentMemberInfo, loadedSeminarsList);
      applyFiltersAndRender();
      if (pendingDeepLinkClaimId) {
        const targetSem = loadedSeminarsList.find((s) => String(s.id) === String(pendingDeepLinkClaimId));
        pendingDeepLinkClaimId = null;
        if (targetSem && targetSem.reg_status !== 'attended') {
          openQuickClaimModal(targetSem.id, targetSem.title, targetSem.points_attend);
        }
      }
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
  const notFoundHint = document.getElementById('semNimNotFoundHint');
  if (notFoundHint) notFoundHint.style.display = 'none';
  loadSeminars();
}

let regEmailEditedManually = false;

function _applyRegEmailLookupState({ verified = false, email = '', hasDefaultEmail = false, maskedEmail = '' } = {}) {
  const regEmail = document.getElementById('regEmail');
  const regEmailHint = document.getElementById('regEmailHint');
  if (!regEmail) return;

  if (verified && email) {
    if (!regEmailEditedManually) regEmail.value = email;
    regEmail.required = true;
    regEmail.placeholder = 'nama@student.ums.ac.id';
    if (regEmailHint) {
      regEmailHint.textContent = 'Diisi dari email terverifikasi Anda. Ganti langsung jika ingin memakai email aktif lain.';
    }
  } else if (hasDefaultEmail) {
    if (!regEmailEditedManually) regEmail.value = '';
    regEmail.required = false;
    regEmail.placeholder = maskedEmail ? `Kosongkan = pakai email Koha (${maskedEmail})` : 'Kosongkan = pakai email Koha';
    if (regEmailHint) {
      regEmailHint.textContent = `Email Koha terdeteksi (${maskedEmail || 'tercatat'}). Biarkan kosong untuk memakainya, atau ketik email aktif Anda untuk menggantinya.`;
    }
  } else {
    regEmail.required = true;
    regEmail.placeholder = 'nama@student.ums.ac.id';
    if (regEmailHint) {
      regEmailHint.textContent = 'Masukkan email aktif Anda untuk konfirmasi pendaftaran dan pengiriman E-Sertifikat PDF.';
    }
  }
}

async function lookupKohaEmail(nim) {
  const regNim = document.getElementById('regNim');
  const targetNim = (nim || '').trim().toUpperCase();
  if (!targetNim) {
    _applyRegEmailLookupState();
    return;
  }

  try {
    const res = await fetch(`/api/seminar/lookup-email/?member_id=${encodeURIComponent(targetNim)}`);
    const data = await res.json();
    if ((regNim?.value || '').trim().toUpperCase() !== targetNim) return;
    _applyRegEmailLookupState({
      verified: Boolean(data.verified),
      email: data.email || '',
      hasDefaultEmail: Boolean(data.has_default_email),
      maskedEmail: data.masked_email || '',
    });
  } catch (err) {
    console.warn('Koha email lookup failed:', err);
  }
}

function openRegModal(seminarId, seminarTitle, pointsRegister) {
  const overlay = document.getElementById('seminarRegOverlay');
  const titleEl = document.getElementById('regModalSeminarTitle');
  const idEl = document.getElementById('regSeminarId');
  const regNim = document.getElementById('regNim');
  const regEmail = document.getElementById('regEmail');
  const btnTextEl = document.getElementById('regSubmitBtnText');

  regEmailEditedManually = false;
  if (idEl) idEl.value = seminarId;
  if (titleEl) titleEl.textContent = seminarTitle;
  if (btnTextEl) {
    const pts = Number(pointsRegister);
    btnTextEl.textContent = Number.isFinite(pts)
      ? `Konfirmasi & Daftar Sekarang (+${pts} XP)`
      : 'Konfirmasi & Daftar Sekarang';
  }

  const checkNim = (document.getElementById('nimInput')?.value || localStorage.getItem('seminar_nim') || '').trim();
  if (regNim) regNim.value = checkNim || '';
  if (regEmail) regEmail.value = '';
  _applyRegEmailLookupState();

  if (checkNim) {
    if (isCurrentIdentityVerified && currentMemberInfo && currentMemberInfo.member_id?.toUpperCase() === checkNim.toUpperCase() && currentMemberInfo.email) {
      _applyRegEmailLookupState({ verified: true, email: currentMemberInfo.email, hasDefaultEmail: true });
    } else {
      lookupKohaEmail(checkNim);
    }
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
  if (btnTextEl) btnTextEl.textContent = `Klaim Kehadiran (+${points ?? 15} XP)`;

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
      const readyParts = [];
      if (data.certificate_url) readyParts.push('E-Sertifikat PDF');
      if (data.material_download_url || data.material_url) readyParts.push('Materi seminar');
      const msg = readyParts.length
        ? `${data.message} ${readyParts.join(' & ')} siap diakses!`
        : ((data.has_certificate || data.has_material) && !data.identity_verified
          ? `${data.message} Verifikasi email Anda di kartu untuk mengakses E-Sertifikat / Materi.`
          : data.message);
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

async function downloadCertificateFile(linkEl) {
  if (linkEl.dataset.downloading === '1') return;
  const url = linkEl.getAttribute('href');
  const filename = linkEl.dataset.filename || 'e-sertifikat.pdf';
  if (!url) return;

  const origHtml = linkEl.innerHTML;
  linkEl.dataset.downloading = '1';
  linkEl.style.pointerEvents = 'none';
  linkEl.style.opacity = '0.75';
  linkEl.innerHTML = `${ICONS.download(15)} Mengunduh PDF...`;

  try {
    const resp = await fetch(url, { credentials: 'same-origin' });
    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status}`);
    }
    const blob = await resp.blob();
    if (!blob || !blob.size) {
      throw new Error('File PDF kosong');
    }
    const blobUrl = URL.createObjectURL(blob);
    const tempLink = document.createElement('a');
    tempLink.href = blobUrl;
    tempLink.download = filename;
    tempLink.style.display = 'none';
    document.body.appendChild(tempLink);
    tempLink.click();
    tempLink.remove();
    setTimeout(() => URL.revokeObjectURL(blobUrl), 2000);
    showToast(ICONS.checkCircle(20, 'var(--green)'), 'E-Sertifikat PDF berhasil diunduh.', 3000);
  } catch (err) {
    console.error('Certificate download failed:', err);
    showToast(ICONS.closeCircle(20, 'var(--red)'), 'Gagal mengunduh E-Sertifikat. Silakan coba lagi.', 3500);
  } finally {
    delete linkEl.dataset.downloading;
    linkEl.style.pointerEvents = '';
    linkEl.style.opacity = '';
    linkEl.innerHTML = origHtml;
  }
}

function openVerifyOwnerModal(seminarTitle) {
  const overlay = document.getElementById('seminarVerifyOverlay');
  const titleEl = document.getElementById('verifyModalSeminarTitle');
  const nimEl = document.getElementById('verifyNim');
  const emailEl = document.getElementById('verifyEmail');

  const activeNim = (currentMemberInfo?.member_id || document.getElementById('nimInput')?.value || localStorage.getItem('seminar_nim') || '').trim().toUpperCase();
  if (!activeNim) {
    showToast(ICONS.alertCircle(20, 'var(--gold)'), 'Masukkan NIM terlebih dahulu pada kolom Cek Status.', 3000);
    return;
  }

  if (nimEl) nimEl.value = activeNim;
  if (titleEl && seminarTitle) {
    titleEl.textContent = `Cocokkan email resmi Koha / pendaftaran untuk membuka akses pada kegiatan "${seminarTitle}".`;
  }
  if (emailEl) {
    emailEl.value = '';
    setTimeout(() => emailEl.focus(), 150);
  }
  overlay?.classList.add('open');
}

function closeVerifyOwnerModal() {
  document.getElementById('seminarVerifyOverlay')?.classList.remove('open');
}

function openEditEmailModal() {
  const overlay = document.getElementById('seminarEditEmailOverlay');
  const nimEl = document.getElementById('editEmailNim');
  const emailEl = document.getElementById('editEmailInput');
  const activeNim = (currentMemberInfo?.member_id || document.getElementById('nimInput')?.value || '').trim().toUpperCase();
  if (!activeNim) return;

  if (nimEl) nimEl.value = activeNim;
  if (emailEl) {
    emailEl.value = currentMemberInfo?.email || '';
    setTimeout(() => {
      emailEl.focus();
      emailEl.select();
    }, 150);
  }
  overlay?.classList.add('open');
}

function closeEditEmailModal() {
  document.getElementById('seminarEditEmailOverlay')?.classList.remove('open');
}

async function submitEditSeminarEmail(e) {
  e.preventDefault();
  const btn = document.getElementById('btnSubmitEditEmail');
  const origHtml = btn ? btn.innerHTML : '';
  if (btn) {
    btn.disabled = true;
    btn.textContent = 'Menyimpan...';
  }

  const memberId = document.getElementById('editEmailNim')?.value.trim() || '';
  const email = document.getElementById('editEmailInput')?.value.trim() || '';

  try {
    const res = await fetch('/api/seminar/update-email/', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': getCsrfToken(),
      },
      body: JSON.stringify({ member_id: memberId, email }),
    });
    const data = await res.json();
    if (data.success) {
      showToast(ICONS.checkCircle(20, 'var(--green)'), data.message || 'Email diperbarui.', 3500);
      closeEditEmailModal();
      await loadSeminars();
    } else {
      showToast(ICONS.closeCircle(20, 'var(--red)'), data.error || 'Gagal memperbarui email.', 4000);
    }
  } catch (err) {
    console.error('Update email failed:', err);
    showToast(ICONS.closeCircle(20, 'var(--red)'), 'Terjadi kesalahan jaringan.', 3500);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = origHtml;
    }
  }
}

async function submitVerifyOwner(e) {
  e.preventDefault();
  const btn = document.getElementById('btnSubmitVerifyOwner');
  const origHtml = btn ? btn.innerHTML : '';
  if (btn) {
    btn.disabled = true;
    btn.textContent = 'Memverifikasi...';
  }

  const memberId = document.getElementById('verifyNim')?.value.trim() || '';
  const email = document.getElementById('verifyEmail')?.value.trim() || '';

  try {
    const res = await fetch('/api/seminar/verify-owner/', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': getCsrfToken(),
      },
      body: JSON.stringify({ member_id: memberId, email }),
    });
    const data = await res.json();
    if (data.success) {
      showToast(ICONS.checkCircle(20, 'var(--green)'), data.message || 'Verifikasi berhasil.', 3500);
      closeVerifyOwnerModal();
      await loadSeminars();
    } else {
      showToast(ICONS.closeCircle(20, 'var(--red)'), data.error || 'Verifikasi gagal.', 4000);
    }
  } catch (err) {
    console.error('Owner verification failed:', err);
    showToast(ICONS.closeCircle(20, 'var(--red)'), 'Terjadi kesalahan jaringan saat verifikasi.', 3500);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = origHtml;
    }
  }
}

function bindEvents() {
  document.getElementById('semNimForm')?.addEventListener('submit', (e) => {
    e.preventDefault();
    loadSeminars();
  });
  document.getElementById('btnCheckStatus')?.addEventListener('click', loadSeminars);
  document.getElementById('semClearNimBtn')?.addEventListener('click', clearMemberNim);
  document.getElementById('semEditEmailBtn')?.addEventListener('click', openEditEmailModal);

  document.getElementById('seminarModeFilters')?.addEventListener('click', (e) => {
    const btn = e.target.closest('.sem-filter-btn[data-mode]');
    if (btn) filterSeminarMode(btn.dataset.mode);
  });

  document.getElementById('semSearchInput')?.addEventListener('input', (e) => {
    currentSearchQuery = (e.target.value || '').trim().toLowerCase();
    applyFiltersAndRender();
  });

  document.getElementById('seminarContainer')?.addEventListener('click', (e) => {
    const certLink = e.target.closest('[data-action="download-cert"]');
    if (certLink) {
      e.preventDefault();
      downloadCertificateFile(certLink);
      return;
    }
    const verifyBtn = e.target.closest('[data-action="open-verify"]');
    if (verifyBtn) {
      openVerifyOwnerModal(verifyBtn.dataset.semTitle);
      return;
    }
    const regBtn = e.target.closest('[data-action="open-reg"]');
    if (regBtn) {
      openRegModal(regBtn.dataset.semId, regBtn.dataset.semTitle, regBtn.dataset.points);
      return;
    }
    const claimBtn = e.target.closest('[data-action="open-claim"]');
    if (claimBtn) {
      openQuickClaimModal(claimBtn.dataset.semId, claimBtn.dataset.semTitle, claimBtn.dataset.points);
    }
  });

  document.getElementById('btnCloseRegModal')?.addEventListener('click', closeRegModal);
  document.getElementById('btnCloseClaimModal')?.addEventListener('click', closeClaimModal);
  document.getElementById('btnCloseVerifyModal')?.addEventListener('click', closeVerifyOwnerModal);
  document.getElementById('btnCloseEditEmailModal')?.addEventListener('click', closeEditEmailModal);
  document.getElementById('seminarRegOverlay')?.addEventListener('click', (e) => {
    if (e.target === e.currentTarget) closeRegModal();
  });
  document.getElementById('seminarClaimOverlay')?.addEventListener('click', (e) => {
    if (e.target === e.currentTarget) closeClaimModal();
  });
  document.getElementById('seminarVerifyOverlay')?.addEventListener('click', (e) => {
    if (e.target === e.currentTarget) closeVerifyOwnerModal();
  });
  document.getElementById('seminarEditEmailOverlay')?.addEventListener('click', (e) => {
    if (e.target === e.currentTarget) closeEditEmailModal();
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      closeRegModal();
      closeClaimModal();
      closeVerifyOwnerModal();
      closeEditEmailModal();
    }
  });

  document.getElementById('seminarRegForm')?.addEventListener('submit', submitSeminarRegistration);
  document.getElementById('quickClaimForm')?.addEventListener('submit', submitQuickClaim);
  document.getElementById('verifyOwnerForm')?.addEventListener('submit', submitVerifyOwner);
  document.getElementById('editSeminarEmailForm')?.addEventListener('submit', submitEditSeminarEmail);

  const regEmailInput = document.getElementById('regEmail');
  regEmailInput?.addEventListener('input', () => {
    regEmailEditedManually = true;
  });

  const regNimInput = document.getElementById('regNim');
  if (regNimInput) {
    let debounceTimer = null;
    regNimInput.addEventListener('input', () => {
      clearTimeout(debounceTimer);
      regEmailEditedManually = false;
      const val = regNimInput.value.trim();
      if (!val) {
        if (regEmailInput) regEmailInput.value = '';
        _applyRegEmailLookupState();
        return;
      }
      debounceTimer = setTimeout(() => lookupKohaEmail(val), 350);
    });
  }
}

document.addEventListener('DOMContentLoaded', () => {
  const nimInput = document.getElementById('nimInput');
  const savedNim = localStorage.getItem('seminar_nim');
  const auth = getAuthUser();

  if (nimInput) {
    if (auth.isAuthenticated && auth.memberId) {
      nimInput.value = auth.memberId;
      localStorage.setItem('seminar_nim', auth.memberId);
    } else if (savedNim) {
      nimInput.value = savedNim;
    }
  }

  bindEvents();
  loadSeminars();
});
