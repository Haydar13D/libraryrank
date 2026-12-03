/* Polls /api/admin/badges/ and updates Unfold sidebar counts */

document.addEventListener('DOMContentLoaded', () => {
  const sidebar = document.querySelector('aside');
  if (!sidebar) return;

  function updateBadgeElement(linkElement, count) {
    let badgeSpan = linkElement.querySelector('.bg-primary-600');
    if (!badgeSpan && count > 0) {
      badgeSpan = document.createElement('span');
      badgeSpan.className = 'bg-primary-600 text-white text-xs font-bold px-2 py-0.5 rounded-full ml-auto';
      linkElement.appendChild(badgeSpan);
    }
    if (badgeSpan) {
      if (count > 0) {
        badgeSpan.textContent = count;
        badgeSpan.style.display = 'inline-block';
      } else {
        badgeSpan.style.display = 'none';
      }
    }
  }

  function updateBadges() {
    fetch('/api/admin/badges/')
      .then((res) => res.json())
      .then((data) => {
        if (!data.success) return;
        document.querySelectorAll('aside a').forEach((link) => {
          const href = link.getAttribute('href');
          if (!href) return;
          if (href.includes('leaderboard/redemptionclaim')) {
            updateBadgeElement(link, data.pending_claims);
          }
          if (href.includes('leaderboard/seminarregistration')) {
            updateBadgeElement(link, data.pending_registrations);
          }
        });
      })
      .catch((err) => console.error('Error fetching admin badges:', err));
  }

  updateBadges();
  setInterval(updateBadges, 15000);
});
