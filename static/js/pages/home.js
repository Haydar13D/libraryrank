/* Home Leaderboard Split Arena controller */

import { hydrateAuthWallet } from '@app/header';
import { ICONS } from '@app/icons';
import { renderBooks, renderList, renderNominations, renderPodium } from '@app/leaderboard';
import { fetchMemberDetail } from '@app/member-modal';
import { initMerchRail } from '@app/merch-rail';
import { openRedeemModal } from '@app/redeem';
import { initSearchBar } from '@app/search';
import { showToast } from '@app/toast';

let currentDateFrom = document.getElementById('dateFrom')?.value || '';
let currentDateTo = document.getElementById('dateTo')?.value || '';
let currentSearch = document.getElementById('searchInput')?.value || '';
let currentTab = 'overview';

function openMemberProfile(memberId, role) {
  return fetchMemberDetail(memberId, role, {
    dateFrom: currentDateFrom,
    dateTo: currentDateTo,
  });
}

function setListLoading(containerIds) {
  const skeletonHtml = `
    <div style="display:flex; flex-direction:column; gap:10px; padding:12px 4px;">
      <div class="lb-skeleton" style="height:44px; border-radius:10px;"></div>
      <div class="lb-skeleton" style="height:44px; border-radius:10px; opacity:0.8;"></div>
      <div class="lb-skeleton" style="height:44px; border-radius:10px; opacity:0.6;"></div>
    </div>
  `;
  containerIds.forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.innerHTML = skeletonHtml;
  });
}

async function fetchOverview(params) {
  setListLoading(['overviewList']);
  try {
    const res = await fetch(`/api/overview/?${params}`);
    const data = await res.json();
    const items = data.leaderboard || [];
    renderNominations(data.nominations);
    if (items.length >= 2) {
      renderPodium('podium-overview', items.slice(0, 3), 'student', openMemberProfile);
      renderList('overviewList', items.slice(3), null, {
        scoreKey: 'visits',
        scoreLabel: 'XP',
        rankOffset: 3,
        onSelectMember: openMemberProfile,
      });
    } else {
      const podiumEl = document.getElementById('podium-overview');
      if (podiumEl) podiumEl.innerHTML = '';
      renderList('overviewList', items, null, {
        scoreKey: 'visits',
        scoreLabel: 'XP',
        rankOffset: 0,
        onSelectMember: openMemberProfile,
      });
    }
  } catch (e) {
    console.error(e);
  }
}

async function fetchRole(role, params) {
  setListLoading([
    `list-${role}-xp`,
    `list-${role}-visitors`,
    `list-${role}-borrowers`,
    `list-${role}-seminar`,
  ]);
  try {
    const res = await fetch(`/api/pemustaka-teraktif/?role=${role}&${params}`);
    const data = await res.json();
    const topXp = data.top_xp || [];

    if (topXp.length >= 3) {
      renderPodium(`podium-${role}-xp`, topXp.slice(0, 3), role, openMemberProfile);
      renderList(`list-${role}-xp`, topXp.slice(3), role, {
        scoreKey: 'total_p',
        scoreLabel: 'XP',
        rankOffset: 3,
        onSelectMember: openMemberProfile,
      });
    } else {
      const podiumEl = document.getElementById(`podium-${role}-xp`);
      if (podiumEl) podiumEl.innerHTML = '';
      renderList(`list-${role}-xp`, topXp, role, {
        scoreKey: 'total_p',
        scoreLabel: 'XP',
        rankOffset: 0,
        onSelectMember: openMemberProfile,
      });
    }

    renderList(`list-${role}-visitors`, data.top_pengunjung, role, {
      scoreKey: 'visits',
      scoreLabel: 'Kedatangan',
      onSelectMember: openMemberProfile,
    });
    renderList(`list-${role}-borrowers`, data.top_peminjam, role, {
      scoreKey: 'books',
      scoreLabel: 'Buku',
      onSelectMember: openMemberProfile,
    });
    renderList(`list-${role}-seminar`, data.top_seminar, role, {
      scoreKey: 'visits',
      scoreLabel: 'Seminar',
      onSelectMember: openMemberProfile,
    });
  } catch (e) {
    console.error(e);
  }
}

async function fetchBooks(params) {
  try {
    const res = await fetch(`/api/books/?${params}`);
    const data = await res.json();
    renderBooks(data.books);
    renderList('borrowerList', data.borrowers, null, {
      scoreKey: 'books',
      scoreLabel: 'buku',
      onSelectMember: openMemberProfile,
    });
  } catch (e) {
    console.error(e);
  }
}

function loadTab(tab) {
  const paramsObj = {};
  if (currentDateFrom) paramsObj.date_from = currentDateFrom;
  if (currentDateTo) paramsObj.date_to = currentDateTo;
  if (currentSearch) paramsObj.q = currentSearch;
  const params = new URLSearchParams(paramsObj);

  switch (tab) {
    case 'overview': fetchOverview(params); break;
    case 'students': fetchRole('student', params); break;
    case 'lecturers': fetchRole('lecturer', params); break;
    case 'staff': fetchRole('staff', params); break;
    case 'books': fetchBooks(params); break;
  }
}

function bindToolbarControls() {
  document.querySelectorAll('.tab-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      const tab = btn.dataset.tab;
      document.querySelectorAll('.tab-btn').forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      document.querySelectorAll('.panel').forEach((p) => p.classList.remove('active'));
      document.getElementById(`panel-${tab}`)?.classList.add('active');
      currentTab = tab;
      loadTab(tab);
    });
  });

  const applyDateFilter = () => {
    currentDateFrom = document.getElementById('dateFrom')?.value || '';
    currentDateTo = document.getElementById('dateTo')?.value || '';
    loadTab(currentTab);
    showToast(ICONS.chart(18, 'var(--primary)'), `Filter kustom: ${currentDateFrom} s/d ${currentDateTo}`);
  };
  document.getElementById('btnFilter')?.addEventListener('click', applyDateFilter);
  document.getElementById('dateFrom')?.addEventListener('change', applyDateFilter);
  document.getElementById('dateTo')?.addEventListener('change', applyDateFilter);

  const periodDropdown = document.getElementById('periodDropdown');
  const periodTrigger = document.getElementById('periodDropdownTrigger');
  const periodLabel = document.getElementById('periodDropdownLabel');
  const closePeriodMenu = () => {
    periodDropdown?.classList.remove('open');
    periodTrigger?.setAttribute('aria-expanded', 'false');
  };

  periodTrigger?.addEventListener('click', (e) => {
    e.stopPropagation();
    const isOpen = periodDropdown.classList.toggle('open');
    periodTrigger.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
  });

  document.addEventListener('click', (e) => {
    if (periodDropdown && !periodDropdown.contains(e.target)) closePeriodMenu();
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closePeriodMenu();
  });

  document.querySelectorAll('#periodDropdownMenu .arena-period-option').forEach((opt) => {
    opt.addEventListener('click', () => {
      const preset = opt.dataset.preset;
      const drawer = document.getElementById('customDateDrawer');
      const today = new Date();
      const todayIso = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`;

      document.querySelectorAll('#periodDropdownMenu .arena-period-option').forEach((o) => {
        const isCurrent = o === opt;
        o.classList.toggle('active', isCurrent);
        o.setAttribute('aria-selected', isCurrent ? 'true' : 'false');
      });

      closePeriodMenu();

      if (preset === 'custom') {
        if (periodLabel) periodLabel.textContent = 'Kustom';
        if (drawer) drawer.style.display = 'inline-flex';
        return;
      }

      if (drawer) drawer.style.display = 'none';
      let fromIso = '';
      let toIso = todayIso;
      let label = 'Semester Ini';

      if (preset === 'semester') {
        fromIso = periodDropdown?.dataset.semesterFrom || '';
        toIso = periodDropdown?.dataset.semesterTo || todayIso;
      } else if (preset === 'month') {
        const y = today.getFullYear();
        const m = String(today.getMonth() + 1).padStart(2, '0');
        fromIso = `${y}-${m}-01`;
        label = 'Bulan Ini';
      } else if (preset === 'year') {
        fromIso = `${today.getFullYear()}-01-01`;
        label = 'Tahun Ini';
      }

      if (periodLabel) periodLabel.textContent = label;
      currentDateFrom = fromIso;
      currentDateTo = toIso;

      const dFromInput = document.getElementById('dateFrom');
      const dToInput = document.getElementById('dateTo');
      if (dFromInput && fromIso) dFromInput.value = fromIso;
      if (dToInput && toIso) dToInput.value = toIso;

      loadTab(currentTab);
      showToast(ICONS.chart(18, 'var(--primary)'), `Periode: ${label}`);
    });
  });

  document.getElementById('btnExcelExport')?.addEventListener('click', () => {
    window.location.href = `/export/excel/?date_from=${encodeURIComponent(currentDateFrom)}&date_to=${encodeURIComponent(currentDateTo)}`;
    showToast(ICONS.chart(20, 'var(--green)'), 'Downloading Excel...');
  });

  document.getElementById('btnPdfExport')?.addEventListener('click', () => {
    window.location.href = `/export/pdf/?date_from=${encodeURIComponent(currentDateFrom)}&date_to=${encodeURIComponent(currentDateTo)}`;
    showToast(ICONS.book(20, 'var(--red)'), 'Downloading PDF...');
  });
}

document.addEventListener('DOMContentLoaded', () => {
  if (!document.getElementById('panel-overview') && !document.querySelector('.tab-btn[data-tab]')) return;

  currentSearch = initSearchBar({
    onSearchChange: (q) => {
      currentSearch = q;
      loadTab(currentTab);
    },
    onSelectMember: openMemberProfile,
  });

  initMerchRail({
    onSelectReward: (id, name, cost, stock) => openRedeemModal(id, name, cost, stock),
  });

  bindToolbarControls();
  loadTab('overview');

  window.addEventListener('librank:refresh', () => {
    hydrateAuthWallet();
    loadTab(currentTab);
  });
});
