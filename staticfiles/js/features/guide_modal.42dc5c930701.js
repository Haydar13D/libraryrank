/* Guide (Panduan) Modal with interactive tabs */

import { ICONS } from '@app/icons';
import { openModal } from '@app/modal';

export function openPanduanModal() {
  openModal(`
    <div class="guide-modal-wrapper" style="text-align:left;">
      <h2 style="display:flex; align-items:center; gap:10px; margin-bottom:20px; font-size:1.35rem; color:var(--text); font-weight:800; padding-right:32px;">
        ${ICONS.book(24, 'var(--gold)')}
        Panduan Leaderboard LibraryRank
      </h2>

      <div class="guide-tabs" style="display:flex; border-bottom:1px solid var(--border); margin-bottom:22px; gap:6px; overflow-x:auto; padding-bottom:4px;">
        <button class="guide-tab-btn active" data-guide-tab="about" style="flex:1; padding:10px 8px; border:none; background:none; font-family:inherit; font-size:0.85rem; font-weight:700; color:var(--gold); border-bottom:2px solid var(--gold); cursor:pointer; text-align:center; transition:all 0.15s; white-space:nowrap; display:flex; align-items:center; justify-content:center; gap:6px;">${ICONS.book(16, 'var(--gold)')} Tentang</button>
        <button class="guide-tab-btn" data-guide-tab="points" style="flex:1; padding:10px 8px; border:none; background:none; font-family:inherit; font-size:0.85rem; font-weight:700; color:var(--muted); border-bottom:2px solid transparent; cursor:pointer; text-align:center; transition:all 0.15s; white-space:nowrap; display:flex; align-items:center; justify-content:center; gap:6px;">${ICONS.trendUp(16)} Poin (XP)</button>
        <button class="guide-tab-btn" data-guide-tab="badges" style="flex:1; padding:10px 8px; border:none; background:none; font-family:inherit; font-size:0.85rem; font-weight:700; color:var(--muted); border-bottom:2px solid transparent; cursor:pointer; text-align:center; transition:all 0.15s; white-space:nowrap; display:flex; align-items:center; justify-content:center; gap:6px;">${ICONS.trophy(16)} Badges</button>
        <button class="guide-tab-btn" data-guide-tab="levels" style="flex:1; padding:10px 8px; border:none; background:none; font-family:inherit; font-size:0.85rem; font-weight:700; color:var(--muted); border-bottom:2px solid transparent; cursor:pointer; text-align:center; transition:all 0.15s; white-space:nowrap; display:flex; align-items:center; justify-content:center; gap:6px;">${ICONS.shield(16)} Levels</button>
      </div>

      <div class="guide-panels">
        <div class="guide-panel active" id="gpanel-about" style="display:block;">
          <p style="font-size:0.92rem; line-height:1.65; color:var(--text); margin-bottom:16px;">
            Selamat datang di <strong>LibraryRank</strong>, platform gamifikasi resmi Perpustakaan UMS! Platform ini dirancang khusus untuk mengapresiasi keaktifan kunjungan fisik, literasi, peminjaman buku, serta keikutsertaan event ilmiah dari para civitas akademika (Mahasiswa, Dosen, &amp; Tendik/Staff).
          </p>
          <div style="background:var(--surface2); border-left:4px solid var(--gold); padding:14px 16px; border-radius:6px; margin-top:16px; font-size:0.86rem; line-height:1.6; color:var(--text);">
            <strong style="color:var(--gold); display:flex; align-items:center; gap:6px; margin-bottom:6px; font-size:0.92rem;">
              ${ICONS.target(18, 'var(--gold)')} Misi Utama Kami:
            </strong>
            Membangun atmosfer akademik yang kompetitif dan menyenangkan, serta memotivasi minat baca melalui perolehan poin prestasi, lencana kehormatan (badges), dan reward eksklusif perpustakaan.
          </div>
        </div>

        <div class="guide-panel" id="gpanel-points" style="display:none;">
          <p style="font-size:0.9rem; color:var(--muted); margin-bottom:14px;">Dapatkan poin XP (Experience Points) dari setiap aktivitas keaktifan Anda di perpustakaan:</p>
          <div style="display:flex; flex-direction:column; gap:10px;">
            <div style="display:flex; align-items:center; justify-content:space-between; padding:12px; border-radius:10px; border:1px solid var(--border); background:var(--surface2);">
              <div style="display:flex; align-items:center; gap:10px;">
                <span style="display:flex; align-items:center;">${ICONS.walk(22, 'var(--primary)')}</span>
                <div>
                  <strong style="display:block; font-size:0.92rem; color:var(--text);">Kunjungan Fisik (Gate Scan)</strong>
                  <span style="font-size:0.78rem; color:var(--muted);">Terdeteksi otomatis saat memindai kartu di pintu masuk.</span>
                </div>
              </div>
              <strong style="color:var(--primary); font-size:1rem; font-variant-numeric:tabular-nums;">+10 XP</strong>
            </div>

            <div style="display:flex; align-items:center; justify-content:space-between; padding:12px; border-radius:10px; border:1px solid var(--border); background:var(--surface2);">
              <div style="display:flex; align-items:center; gap:10px;">
                <span style="display:flex; align-items:center;">${ICONS.book(22, 'var(--primary)')}</span>
                <div>
                  <strong style="display:block; font-size:0.92rem; color:var(--text);">Peminjaman Buku (Sirkulasi)</strong>
                  <span style="font-size:0.78rem; color:var(--muted);">Dihitung per transaksi peminjaman buku koha yang sah.</span>
                </div>
              </div>
              <strong style="color:var(--primary); font-size:1rem; font-variant-numeric:tabular-nums;">+25 XP</strong>
            </div>

            <div style="display:flex; align-items:center; justify-content:space-between; padding:12px; border-radius:10px; border:1px solid var(--border); background:var(--surface2);">
              <div style="display:flex; align-items:center; gap:10px;">
                <span style="display:flex; align-items:center;">${ICONS.school(22, 'var(--gold)')}</span>
                <div>
                  <strong style="display:block; font-size:0.92rem; color:var(--text);">Seminar &amp; Workshop Literasi</strong>
                  <span style="font-size:0.78rem; color:var(--muted);">Diberikan oleh admin pustakawan saat Anda mengikuti event perpustakaan.</span>
                </div>
              </div>
              <strong style="color:var(--gold); font-size:1rem; font-variant-numeric:tabular-nums;">+15 XP</strong>
            </div>
          </div>
        </div>

        <div class="guide-panel" id="gpanel-badges" style="display:none;">
          <p style="font-size:0.9rem; color:var(--muted); margin-bottom:14px;">Lencana kehormatan yang didapatkan secara otomatis jika memenuhi kriteria tertentu:</p>
          <div style="display:flex; flex-direction:column; gap:10px;">
            <div style="display:flex; align-items:center; gap:12px; padding:12px; border-radius:10px; border:1px solid var(--border); background:var(--surface2);">
              <div style="width:44px; height:44px; display:flex; align-items:center; justify-content:center; background:var(--surface); border:1px solid var(--border); border-radius:50%; flex-shrink:0;">
                ${ICONS.trophy(22, 'var(--silver)')}
              </div>
              <div>
                <strong style="display:block; font-size:0.95rem; color:var(--text); font-weight:700;">Weekly Warrior</strong>
                <span style="font-size:0.8rem; color:var(--muted);">Melakukan kunjungan fisik ke perpustakaan minimal 3 kali dalam seminggu.</span>
              </div>
            </div>

            <div style="display:flex; align-items:center; gap:12px; padding:12px; border-radius:10px; border:1px solid var(--border); background:var(--surface2);">
              <div style="width:44px; height:44px; display:flex; align-items:center; justify-content:center; background:var(--surface); border:1px solid var(--border); border-radius:50%; flex-shrink:0;">
                ${ICONS.book(22, 'var(--primary)')}
              </div>
              <div>
                <strong style="display:block; font-size:0.95rem; color:var(--text); font-weight:700;">Book Worm</strong>
                <span style="font-size:0.8rem; color:var(--muted);">Meminjam lebih dari 5 buku dalam periode satu semester.</span>
              </div>
            </div>

            <div style="display:flex; align-items:center; gap:12px; padding:12px; border-radius:10px; border:1px solid var(--border); background:var(--surface2);">
              <div style="width:44px; height:44px; display:flex; align-items:center; justify-content:center; background:var(--gold-bg); border:1px solid rgba(217,119,6,0.28); border-radius:50%; flex-shrink:0;">
                ${ICONS.crown(22, 'var(--gold)')}
              </div>
              <div>
                <strong style="display:block; font-size:0.95rem; color:var(--text); font-weight:700;">Library Legend</strong>
                <span style="font-size:0.8rem; color:var(--muted);">Menembus jajaran prestisius Top 10 Leaderboard pada bulan berjalan.</span>
              </div>
            </div>
          </div>
        </div>

        <div class="guide-panel" id="gpanel-levels" style="display:none;">
          <p style="font-size:0.9rem; color:var(--muted); margin-bottom:12px;">Akumulasi XP Anda menentukan tingkatan profil level Anda:</p>
          <div class="guide-levels-grid">
            <div style="padding:10px; border-radius:8px; border:1px solid var(--border); text-align:center; background:var(--surface2);">
              <div style="font-weight:700; font-size:0.9rem; color:var(--text-secondary);">Pengunjung</div>
              <div style="font-size:0.75rem; color:var(--muted); margin-top:2px;">0 - 100 XP</div>
            </div>
            <div style="padding:10px; border-radius:8px; border:1px solid var(--border); text-align:center; background:var(--surface2);">
              <div style="font-weight:700; font-size:0.9rem; color:var(--text); display:flex; align-items:center; justify-content:center; gap:4px;">${ICONS.book(15, 'var(--primary)')} Pembaca</div>
              <div style="font-size:0.75rem; color:var(--muted); margin-top:2px;">101 - 300 XP</div>
            </div>
            <div style="padding:10px; border-radius:8px; border:1px solid var(--border); text-align:center; background:var(--surface2);">
              <div style="font-weight:700; font-size:0.9rem; color:var(--text); display:flex; align-items:center; justify-content:center; gap:4px;">${ICONS.feather(15, 'var(--primary)')} Pelajar</div>
              <div style="font-size:0.75rem; color:var(--muted); margin-top:2px;">301 - 700 XP</div>
            </div>
            <div style="padding:10px; border-radius:8px; border:1px solid var(--border); text-align:center; background:var(--surface2);">
              <div style="font-weight:700; font-size:0.9rem; color:var(--primary); display:flex; align-items:center; justify-content:center; gap:4px;">${ICONS.flask(15, 'var(--primary)')} Peneliti</div>
              <div style="font-size:0.75rem; color:var(--muted); margin-top:2px;">701 - 1500 XP</div>
            </div>
            <div style="padding:10px; border-radius:8px; border:1px solid var(--border); text-align:center; background:var(--surface2);">
              <div style="font-weight:700; font-size:0.9rem; color:var(--primary); display:flex; align-items:center; justify-content:center; gap:4px;">${ICONS.school(15, 'var(--gold)')} Cendekia</div>
              <div style="font-size:0.75rem; color:var(--muted); margin-top:2px;">1501 - 3000 XP</div>
            </div>
            <div style="padding:10px; border-radius:8px; border:1px solid rgba(217,119,6,0.35); text-align:center; background:var(--gold-bg);">
              <div style="font-weight:700; font-size:0.9rem; color:var(--gold); display:flex; align-items:center; justify-content:center; gap:4px;">${ICONS.crown(15, 'var(--gold)')} Legenda Perpus</div>
              <div style="font-size:0.75rem; color:var(--muted); margin-top:2px;">3001+ XP</div>
            </div>
          </div>
        </div>
      </div>
    </div>
  `);

  const container = document.getElementById('modalBody');
  const tabBtns = container?.querySelectorAll('.guide-tab-btn') || [];
  const panels = container?.querySelectorAll('.guide-panel') || [];

  tabBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      const activeTab = btn.dataset.guideTab;
      tabBtns.forEach((b) => {
        b.style.color = 'var(--muted)';
        b.style.borderBottom = '3px solid transparent';
        b.classList.remove('active');
      });
      btn.style.color = 'var(--gold)';
      btn.style.borderBottom = '3px solid var(--gold)';
      btn.classList.add('active');

      panels.forEach((p) => {
        p.style.display = 'none';
        p.classList.remove('active');
      });
      const activePanel = container.querySelector(`#gpanel-${activeTab}`);
      if (activePanel) {
        activePanel.style.display = 'block';
        activePanel.classList.add('active');
      }
    });
  });
}
