/**
 * LIBRARYRANK TV / KIOSK DISPLAY CONTROLLER
 * Handles auto-carousel, live clock, fullscreen, and background polling.
 */

const KIOSK_CONFIG = {
  SLIDE_DURATION_SEC: 15,
  POLL_INTERVAL_SEC: 60,
};

let currentSlideIdx = 0;
let totalSlides = 3;
let slideTimer = null;
let progressTimer = null;
let progressVal = 0;
let isPaused = false;
let dailyChartInstance = null;

document.addEventListener('DOMContentLoaded', () => {
  initClock();
  initCarousel();
  initFullscreen();
  initThemeToggle();
  fetchKioskData();

  // Polling data every 60s
  setInterval(fetchKioskData, KIOSK_CONFIG.POLL_INTERVAL_SEC * 1000);
});

/* -------------------------------------------------------------
   CLOCK & DATE
   ------------------------------------------------------------- */
function initClock() {
  const timeEl = document.getElementById('kioskTime');
  const dateEl = document.getElementById('kioskDate');

  function updateClock() {
    const now = new Date();

    // Time format (HH:mm:ss WIB)
    const hours = String(now.getHours()).padStart(2, '0');
    const mins = String(now.getMinutes()).padStart(2, '0');
    const secs = String(now.getSeconds()).padStart(2, '0');
    timeEl.textContent = `${hours}:${mins}:${secs} WIB`;

    // Date format in Indonesian
    const options = { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' };
    dateEl.textContent = now.toLocaleDateString('id-ID', options);
  }

  updateClock();
  setInterval(updateClock, 1000);
}

/* -------------------------------------------------------------
   CAROUSEL & PROGRESS BAR
   ------------------------------------------------------------- */
function initCarousel() {
  const slides = document.querySelectorAll('.kiosk-slide');
  totalSlides = slides.length;

  const dotsContainer = document.getElementById('kioskDots');
  dotsContainer.innerHTML = '';

  for (let i = 0; i < totalSlides; i++) {
    const dot = document.createElement('div');
    dot.className = `kiosk-dot ${i === 0 ? 'active' : ''}`;
    dot.addEventListener('click', () => {
      goToSlide(i);
    });
    dotsContainer.appendChild(dot);
  }

  startSlideCycle();

  // Keyboard navigation
  document.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowRight') {
      nextSlide();
    } else if (e.key === 'ArrowLeft') {
      prevSlide();
    } else if (e.key === ' ') {
      e.preventDefault();
      togglePause();
    }
  });
}

function startSlideCycle() {
  clearInterval(progressTimer);
  progressVal = 0;
  updateProgressBar(0);

  const stepMs = 100;
  const totalSteps = (KIOSK_CONFIG.SLIDE_DURATION_SEC * 1000) / stepMs;
  const increment = 100 / totalSteps;

  progressTimer = setInterval(() => {
    if (!isPaused) {
      progressVal += increment;
      updateProgressBar(progressVal);

      if (progressVal >= 100) {
        nextSlide();
      }
    }
  }, stepMs);
}

function updateProgressBar(val) {
  const bar = document.getElementById('kioskProgressBar');
  if (bar) {
    bar.style.width = `${Math.min(100, val)}%`;
  }
}

function goToSlide(idx) {
  const slides = document.querySelectorAll('.kiosk-slide');
  const dots = document.querySelectorAll('.kiosk-dot');

  slides.forEach((s, i) => {
    s.classList.toggle('active', i === idx);
  });

  dots.forEach((d, i) => {
    d.classList.toggle('active', i === idx);
  });

  currentSlideIdx = idx;
  startSlideCycle();
}

function nextSlide() {
  const nextIdx = (currentSlideIdx + 1) % totalSlides;
  goToSlide(nextIdx);
}

function prevSlide() {
  const prevIdx = (currentSlideIdx - 1 + totalSlides) % totalSlides;
  goToSlide(prevIdx);
}

function togglePause() {
  isPaused = !isPaused;
  const badge = document.getElementById('kioskLiveBadge') || document.querySelector('.kiosk-live-badge');
  if (badge) {
    badge.innerHTML = isPaused
      ? '<svg class="svg-icon" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:middle; margin-right:4px;"><rect x="6" y="4" width="4" height="16"></rect><rect x="14" y="4" width="4" height="16"></rect></svg> PAUSED'
      : '<span class="live-dot"></span> LIVE';
  }
}

/* -------------------------------------------------------------
   FULLSCREEN & THEME TOGGLE
   ------------------------------------------------------------- */
function initFullscreen() {
  const btn = document.getElementById('btnFullscreen');
  if (!btn) return;

  btn.addEventListener('click', () => {
    if (!document.fullscreenElement) {
      document.documentElement.requestFullscreen().catch((err) => {
        console.warn('Fullscreen error:', err);
      });
    } else {
      document.exitFullscreen().catch((err) => {
        console.warn('Exit fullscreen error:', err);
      });
    }
  });
}

function initThemeToggle() {
  const btn = document.getElementById('btnThemeToggle');
  if (!btn) return;

  btn.addEventListener('click', () => {
    const current = document.documentElement.getAttribute('data-theme') || 'dark';
    const next = current === 'light' ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', next);
    localStorage.setItem('kiosk_theme', next);

    if (dailyChartInstance) {
      const isLight = next === 'light';
      const gridColor = isLight ? 'rgba(0, 0, 0, 0.06)' : 'rgba(255, 255, 255, 0.05)';
      const tickColor = isLight ? '#64748b' : '#94a3b8';
      const strokeColor = isLight ? '#2F3185' : '#818CF8';
      const fillColor = isLight ? 'rgba(47, 49, 133, 0.12)' : 'rgba(129, 140, 248, 0.16)';
      dailyChartInstance.data.datasets[0].borderColor = strokeColor;
      dailyChartInstance.data.datasets[0].backgroundColor = fillColor;
      dailyChartInstance.data.datasets[0].pointBackgroundColor = strokeColor;
      dailyChartInstance.options.scales.x.grid.color = gridColor;
      dailyChartInstance.options.scales.x.ticks.color = tickColor;
      dailyChartInstance.options.scales.y.grid.color = gridColor;
      dailyChartInstance.options.scales.y.ticks.color = tickColor;
      dailyChartInstance.update();
    }
  });
}

/* -------------------------------------------------------------
   DATA FETCHING & DOM POPULATION
   ------------------------------------------------------------- */
async function fetchKioskData() {
  try {
    const dFrom = document.body.dataset.dateFrom || '';
    const dTo = document.body.dataset.dateTo || '';
    const params = new URLSearchParams();
    if (dFrom) params.append('date_from', dFrom);
    if (dTo) params.append('date_to', dTo);
    params.append('include_kiosk', '1');
    const qs = `?${params.toString()}`;

    const overviewRes = await fetch(`/api/overview/${qs}`);
    if (!overviewRes.ok) throw new Error('Failed to fetch overview');
    const data = await overviewRes.json();

    renderLeaderboardSlide(data.leaderboard || []);
    if (data.kiosk) {
      renderSeminarsSlide(data.kiosk.seminars || []);
      renderPointPolicies(data.kiosk.policies || {});
    }
    renderStatsSlide(data);
  } catch (err) {
    console.error('Error fetching kiosk data:', err);
  }
}

function escapeKioskHtml(str) {
  return String(str || '').replace(/[&<>"']/g, (m) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m]
  ));
}

function renderSeminarsSlide(seminars) {
  const grid = document.getElementById('kioskSeminarGrid');
  if (!grid) return;

  if (!seminars || !seminars.length) {
    grid.innerHTML = `
      <div class="seminar-kiosk-card" style="grid-column: 1 / -1; align-items:center; justify-content:center; text-align:center;">
        <h3 style="color:var(--text-primary); font-size:1.2rem;">Belum Ada Seminar Mendatang</h3>
        <p style="color:var(--text-secondary); margin-top:4px;">Nantikan jadwal seminar &amp; workshop literasi menarik berikutnya di Perpustakaan UMS.</p>
      </div>`;
    return;
  }

  grid.innerHTML = seminars.map((sem) => {
    const posterHtml = sem.image_url
      ? `<div class="seminar-kiosk-poster"><img src="${escapeKioskHtml(sem.image_url)}" alt="${escapeKioskHtml(sem.title)}" loading="lazy"></div>`
      : '';
    const descHtml = sem.description
      ? `<div class="seminar-kiosk-desc">${escapeKioskHtml(sem.description.split(/\s+/).slice(0, 22).join(' '))}</div>`
      : '';
    const quotaRow = Number(sem.max_participants || 0) > 0
      ? `<div class="meta-row"><span>${sem.is_full ? `Kuota Penuh (${sem.max_participants} peserta)` : `Sisa Kuota: ${sem.remaining_quota} / ${sem.max_participants}`}</span></div>`
      : '';
    return `
      <div class="seminar-kiosk-card">
        <div>
          <div class="seminar-kiosk-top">
            <span class="seminar-type-tag">${escapeKioskHtml((sem.category_display || 'SEMINAR').toUpperCase())}</span>
            <span class="seminar-xp-pill">+${Number(sem.points_attend || 0)} XP &middot; ${escapeKioskHtml(sem.reg_status || '')}</span>
          </div>
          ${posterHtml}
          <div class="seminar-kiosk-title">${escapeKioskHtml(sem.title)}</div>
          <div class="seminar-kiosk-speaker"><span>${escapeKioskHtml(sem.speaker)}</span></div>
          ${descHtml}
        </div>
        <div class="seminar-kiosk-meta">
          <div class="meta-row"><span>${escapeKioskHtml(sem.date_label)} &bull; ${escapeKioskHtml(sem.time_label)}</span></div>
          <div class="meta-row"><span>Pendaftaran: ${escapeKioskHtml(sem.reg_window)}</span></div>
          ${quotaRow}
        </div>
      </div>`;
  }).join('');
}

function renderPointPolicies(policies) {
  const vEl = document.getElementById('policyVisitXp');
  const bEl = document.getElementById('policyBorrowXp');
  const sEl = document.getElementById('policySeminarXp');
  if (vEl && policies.visit_xp !== undefined) vEl.textContent = `+${policies.visit_xp} XP`;
  if (bEl && policies.borrow_xp !== undefined) bEl.textContent = `+${policies.borrow_xp} XP`;
  if (sEl && policies.seminar_xp !== undefined) sEl.textContent = `+${policies.seminar_xp} XP`;
}

function getAvatarColor(rank) {
  if (rank === 1) return '#f59e0b';
  if (rank === 2) return '#94a3b8';
  if (rank === 3) return '#d97706';
  const colors = ['#2F3185', '#3b82f6', '#8b5cf6', '#6366f1', '#10b981', '#ec4899'];
  return colors[rank % colors.length];
}

function getInitials(name) {
  if (!name) return 'U';
  const parts = name.trim().split(' ');
  if (parts.length === 1) return parts[0].substring(0, 2).toUpperCase();
  return (parts[0][0] + parts[1][0]).toUpperCase();
}

function renderKioskAvatar(name, id, initials, fontSize = '1.8rem') {
  const seed = encodeURIComponent(name || id || '');
  const alt = escapeKioskHtml(name || id || '');
  const safeInitials = escapeKioskHtml(initials || getInitials(name));
  return `<img src="https://api.dicebear.com/7.x/avataaars/svg?seed=${seed}" alt="${alt}" style="width:100%; height:100%; object-fit:cover; display:block;" onerror="this.outerHTML='<span style=&quot;font-size:${fontSize}; font-weight:800;&quot;>${safeInitials}</span>';">`;
}

function renderLeaderboardSlide(members) {
  const list = Array.isArray(members) ? members : [];
  const slots = [
    { rank: 1, m: list[0], fontSize: '2.2rem', fallbackLabel: 'Belum ada' },
    { rank: 2, m: list[1], fontSize: '1.8rem', fallbackLabel: '-' },
    { rank: 3, m: list[2], fontSize: '1.8rem', fallbackLabel: '-' },
  ];

  slots.forEach(({ rank, m, fontSize, fallbackLabel }) => {
    const nameEl = document.getElementById(`podiumName${rank}`);
    const subEl = document.getElementById(`podiumSub${rank}`);
    const xpEl = document.getElementById(`podiumXp${rank}`);
    const avatarEl = document.getElementById(`podiumAvatar${rank}`);
    if (m) {
      if (nameEl) nameEl.textContent = m.name || m.id;
      if (subEl) subEl.textContent = m.faculty ? `${m.faculty} • ${m.id}` : (m.id || '');
      if (xpEl) xpEl.textContent = `${(m.visits || 0).toLocaleString('id-ID')} XP`;
      if (avatarEl) avatarEl.innerHTML = renderKioskAvatar(m.name, m.id, m.initials, fontSize);
    } else {
      if (nameEl) nameEl.textContent = fallbackLabel;
      if (subEl) subEl.textContent = '-';
      if (xpEl) xpEl.textContent = '0 XP';
      if (avatarEl) avatarEl.textContent = `#${rank}`;
    }
  });

  // Runners up (Rank 4 to 10)
  const runnersList = document.getElementById('runnersList');
  if (runnersList) {
    runnersList.innerHTML = '';
    const runners = list.slice(3, 10);
    if (runners.length === 0) {
      runnersList.innerHTML = '<div style="padding:18px; text-align:center; color:var(--text-muted); font-size:0.9rem;">Belum ada data peringkat berikutnya.</div>';
      return;
    }
    runners.forEach((m, idx) => {
      const rankNum = idx + 4;
      const card = document.createElement('div');
      card.className = 'runner-card';
      const subInfo = m.faculty ? `${m.faculty} • ${m.id}` : (m.id || '');
      card.innerHTML = `
        <div class="runner-left">
          <div class="runner-rank">#${rankNum}</div>
          <div class="runner-avatar">${renderKioskAvatar(m.name, m.id, m.initials, '0.78rem')}</div>
          <div class="runner-name-group">
            <div class="runner-name" title="${escapeKioskHtml(m.name)}">${escapeKioskHtml(m.name)}</div>
            <div class="runner-faculty">${escapeKioskHtml(subInfo)}</div>
          </div>
        </div>
        <div class="runner-right">
          <div class="runner-xp">${(m.visits || 0).toLocaleString('id-ID')} XP</div>
          <div class="runner-level">${escapeKioskHtml(m.level ? m.level.name : 'Reader')}</div>
        </div>
      `;
      runnersList.appendChild(card);
    });
  }
}

function renderStatsSlide(data) {
  const stats = data.stats || {};
  const totalVisits = stats.total_visitors !== undefined ? stats.total_visitors : (data.total_visits || 0);
  const totalBorrows = stats.total_books !== undefined ? stats.total_books : (data.total_borrows || 0);
  const activeMembers = stats.active_members !== undefined ? stats.active_members : (data.active_members || (data.leaderboard ? data.leaderboard.length : 0));

  const elV = document.getElementById('statVisits');
  const elB = document.getElementById('statBorrows');
  const elM = document.getElementById('statMembers');

  if (elV) elV.textContent = Number(totalVisits).toLocaleString('id-ID');
  if (elB) elB.textContent = Number(totalBorrows).toLocaleString('id-ID');
  if (elM) elM.textContent = Number(activeMembers).toLocaleString('id-ID');

  // Render Daily Visits Chart (Senin - Minggu matching get_live_daily_visits)
  const canvas = document.getElementById('kioskDailyChart');
  if (canvas && window.Chart) {
    const dailyData = Array.isArray(data.daily_visits) && data.daily_visits.length === 7
      ? data.daily_visits
      : [0, 0, 0, 0, 0, 0, 0];
    const days = ['Sen', 'Sel', 'Rab', 'Kam', 'Jum', 'Sab', 'Min'];

    const isDarkTheme = (document.documentElement.getAttribute('data-theme') || 'dark') !== 'light';
    const chartStroke = isDarkTheme ? '#818CF8' : '#2F3185';
    const chartFill = isDarkTheme ? 'rgba(129, 140, 248, 0.16)' : 'rgba(47, 49, 133, 0.12)';

    if (dailyChartInstance) {
      dailyChartInstance.data.datasets[0].data = dailyData;
      dailyChartInstance.data.datasets[0].borderColor = chartStroke;
      dailyChartInstance.data.datasets[0].backgroundColor = chartFill;
      dailyChartInstance.data.datasets[0].pointBackgroundColor = chartStroke;
      dailyChartInstance.update();
    } else {
      const ctx = canvas.getContext('2d');
      dailyChartInstance = new Chart(ctx, {
        type: 'line',
        data: {
          labels: days,
          datasets: [{
            label: 'Kunjungan Harian',
            data: dailyData,
            borderColor: chartStroke,
            backgroundColor: chartFill,
            borderWidth: 3,
            tension: 0.4,
            fill: true,
            pointBackgroundColor: chartStroke,
            pointBorderColor: '#ffffff',
            pointRadius: 5,
            pointHoverRadius: 7
          }]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: {
            legend: { display: false },
            tooltip: {
              backgroundColor: '#111827',
              titleColor: '#ffffff',
              bodyColor: '#A5B4FC',
              displayColors: false,
              padding: 10
            }
          },
          scales: {
            x: {
              grid: { color: 'rgba(255, 255, 255, 0.05)' },
              ticks: { color: '#94a3b8', font: { family: 'Manrope, Inter, sans-serif', weight: '600' } }
            },
            y: {
              grid: { color: 'rgba(255, 255, 255, 0.05)' },
              ticks: { color: '#94a3b8', font: { family: 'Inter, sans-serif' } },
              beginAtZero: true
            }
          }
        }
      });
    }
  }
}
