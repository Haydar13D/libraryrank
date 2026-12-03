/* Shared formatting, HTML escaping, auth/CSRF helpers, and avatar markup */

const INDO_MONTHS_SHORT = ['Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des'];

export function escapeHtml(unsafe) {
  if (unsafe === null || unsafe === undefined) return '';
  return String(unsafe)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

export function escapeAttrJsText(unsafe) {
  return escapeHtml(escapeHtml(unsafe || '').replace(/\\/g, '&#92;'));
}

export function getInitials(name) {
  if (!name) return 'U';
  const parts = String(name).trim().split(' ').filter(Boolean);
  if (parts.length === 1) return parts[0].substring(0, 2).toUpperCase();
  return (parts[0][0] + parts[1][0]).toUpperCase();
}

export function formatIndoDateShort(isoStr) {
  if (!isoStr) return '';
  const match = String(isoStr).match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!match) return String(isoStr);
  const year = Number(match[1]);
  const monthIdx = Number(match[2]) - 1;
  const day = Number(match[3]);
  const monthName = INDO_MONTHS_SHORT[monthIdx];
  return monthName ? `${day} ${monthName} ${year}` : String(isoStr);
}

export function renderAvatarImg(name, id, initials, { bg = '', text = '', fontWeight = 700, fontSize = '' } = {}) {
  const seed = encodeURIComponent(name || id || '');
  const alt = escapeHtml(name || '');
  const fallbackStyleParts = [
    bg ? `background:${bg}` : '',
    text ? `color:${text}` : '',
    'width:100%',
    'height:100%',
    'display:flex',
    'align-items:center',
    'justify-content:center',
    `font-weight:${fontWeight}`,
    fontSize ? `font-size:${fontSize}` : '',
  ].filter(Boolean);

  return `<img src="https://api.dicebear.com/7.x/avataaars/svg?seed=${seed}" alt="${alt}" style="width:100%; height:100%; object-fit:cover;" onerror="this.outerHTML='<span style=\\'${fallbackStyleParts.join(';')};\\'>${escapeAttrJsText(initials)}</span>';">`;
}

export function getAuthUser() {
  try {
    const el = document.getElementById('auth-user-data');
    return el ? JSON.parse(el.textContent || '{}') : {};
  } catch {
    return {};
  }
}

export function getCsrfToken() {
  const meta = document.querySelector('meta[name="csrf-token"]');
  if (meta?.content) return meta.content;
  const formInput = document.querySelector('input[name="csrfmiddlewaretoken"]');
  if (formInput?.value) return formInput.value;
  const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : '';
}
