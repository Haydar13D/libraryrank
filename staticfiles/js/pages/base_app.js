/* Shared bootstrap for every public page extending base.html */

import { initHeader } from '@app/header';
import { initModalShell } from '@app/modal';
import { initThemeToggle } from '@app/theme';
import { openMyClaimsModal } from '@app/claims';
import { openPanduanModal } from '@app/guide';
import { fetchMemberDetail } from '@app/member-modal';

document.addEventListener('DOMContentLoaded', () => {
  initThemeToggle();
  initModalShell();
  initHeader({
    onOpenGuide: openPanduanModal,
    onOpenProfile: (memberId, role) => fetchMemberDetail(memberId, role),
    onOpenClaims: openMyClaimsModal,
  });
});
