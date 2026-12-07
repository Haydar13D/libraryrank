import datetime
import hashlib
from django.db import connections
from django.conf import settings
from django.core.cache import cache
from .models import PointPolicy, BadgeRule, SystemLog, PointTransaction, LevelTier, LeaderboardConfig
import time

def _get_role_from_category(categorycode):
    cat = (categorycode or '').upper()

    # Kategori Eksternal / Non-Aktif / Anggota Luar Biasa (LB) otomatis di-exclude dari klasemen internal UMS
    if cat.startswith('XLB') or cat.startswith('XJSPT') or cat in ['XALMN', 'GUEST', 'CH', 'KELUAR', 'STAF3']:
        return 'unknown'

    # Explicit mapping or sub-string detection
    student_cats = [c.upper() for c in getattr(settings, 'KOHA_STUDENT_CATEGORIES', [])]
    lecturer_cats = [c.upper() for c in getattr(settings, 'KOHA_LECTURER_CATEGORIES', [])]
    staff_cats = [c.upper() for c in getattr(settings, 'KOHA_STAFF_CATEGORIES', [])]
    # Bersihkan XLB, STAF3, dan PT jika terbawa dari .env lama
    staff_cats = [c for c in staff_cats if not c.startswith('XLB') and c not in ['STAF3', 'PT']]
    
    if cat in student_cats or 'STD' in cat or 'MHS' in cat or cat == 'S' or 'MAHASISWA' in cat:
        return 'student'
    if cat in lecturer_cats or 'TC' in cat or 'DSN' in cat or cat == 'L' or 'DOSEN' in cat:
        return 'lecturer'
    if cat in staff_cats or 'STAF' in cat or 'TDK' in cat or 'LIB' in cat or 'TENDIK' in cat or 'PEG' in cat or 'KAR' in cat:
        return 'staff'
    return 'unknown'

def _get_faculty_name(branchcode):
    if not branchcode or branchcode.upper() == 'PUSAT':
        return ''
    branch_map = getattr(settings, 'KOHA_BRANCH_FACULTY_MAP', {})
    return branch_map.get(branchcode, branchcode)

def _get_faculty_color(branchcode):
    # Mapping for colors based on branches
    branch_map = getattr(settings, 'KOHA_BRANCH_FACULTY_MAP', {})
    if not branch_map: return '#4da6ff'
    
    keys = list(branch_map.keys())
    colors = ['#4da6ff','#3de08a','#9b72ff','#ff6eb4','#ff914d','#f5c842','#ff5c5c','#41e0d0']
    
    try:
        idx = keys.index(branchcode)
        return colors[idx % len(colors)]
    except ValueError:
        return '#8892aa'

def _format_initials(name):
    parts = (name or '').split()
    if len(parts) >= 2:
        return (parts[0][0] + parts[-1][0]).upper()
    if name:
        return name[:2].upper()
    return '??'

def _get_satellite_visits(date_from, date_to_plus_1):
    """
    Ambil data kunjungan dari koha_satellite.visitorhistory menggunakan pymysql
    (kompatibel dengan MariaDB lama versi 10.1+).
    Returns: dict {cardnumber: visit_count}
    Hasil dicache 5 menit karena koneksi ke server eksternal paling lambat.
    """
    import pymysql

    # Cache key berdasarkan tanggal range
    cache_key = f"sat_visits_{date_from}_{date_to_plus_1}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    try:
        db = settings.DATABASES.get('satellite', {})
        conn = pymysql.connect(
            host=db.get('HOST', '10.12.0.7'),
            user=db.get('USER', 'pilot_satellite'),
            password=db.get('PASSWORD', ''),
            database=db.get('NAME', 'koha_satellite'),
            port=int(db.get('PORT', 3306)),
            charset='utf8mb4',
            connect_timeout=5,
        )
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT cardnumber, SUM(total) as visit_count
                FROM (
                    SELECT cardnumber, COUNT(*) as total
                    FROM visitorhistory
                    WHERE visittime >= %s AND visittime < %s
                      AND cardnumber IS NOT NULL AND cardnumber != ''
                    GROUP BY cardnumber
                    UNION ALL
                    SELECT cardnumber, COUNT(*) as total
                    FROM visitorcorner
                    WHERE visittime >= %s AND visittime < %s
                      AND cardnumber IS NOT NULL AND cardnumber != ''
                    GROUP BY cardnumber
                ) as gabungan
                GROUP BY cardnumber
            """, [date_from, date_to_plus_1, date_from, date_to_plus_1])
            result = {str(card).strip().upper(): cnt for card, cnt in cursor.fetchall()}
        conn.close()
        cache.set(cache_key, result, 300)  # cache 5 menit
        return result
    except Exception:
        return {}


def _get_koha_auth_maps():
    """
    Cache mapping dari category PRODI, FAKULTAS, UNIT, dan category description di Koha.
    """
    cached = cache.get("koha_auth_values_map")
    if cached is not None:
        return cached
    try:
        mapping = {}
        with connections['koha'].cursor() as cursor:
            cursor.execute("""
                SELECT category, authorised_value, lib
                FROM authorised_values
                WHERE category IN ('PRODI', 'FAKULTAS', 'UNIT')
            """)
            for cat, code, lib in cursor.fetchall():
                if cat and code and lib:
                    mapping[(cat.upper(), code.strip().upper())] = lib.strip()
            
            cursor.execute("SELECT categorycode, description FROM categories")
            for ccode, cdesc in cursor.fetchall():
                if ccode and cdesc:
                    mapping[('CAT', ccode.strip().upper())] = cdesc.strip()
                    
        cache.set("koha_auth_values_map", mapping, 3600)
        return mapping
    except Exception:
        return {}

def _fetch_active_koha_rows(cursor, date_from, date_to_plus_1, satellite_visits):
    """Fetch only Koha patrons who had visits/borrows in the period via indexed queries."""
    cursor.execute(
        """
        SELECT
            borrowernumber,
            COUNT(DISTINCT CASE WHEN type IN ('issue', 'localuse', 'return') THEN DATE(datetime) END) AS visit_count,
            SUM(CASE WHEN type = 'issue' THEN 1 ELSE 0 END) AS borrow_count
        FROM statistics
        WHERE datetime >= %s AND datetime < %s
          AND type IN ('issue', 'localuse', 'return')
          AND borrowernumber IS NOT NULL
        GROUP BY borrowernumber
        """,
        [date_from, date_to_plus_1],
    )
    stat_map = {}
    for row in cursor.fetchall():
        if len(row) >= 3:
            stat_map[row[0]] = (row[1] or 0, row[2] or 0)

    active_bnums = list(stat_map.keys())
    sat_cards = [c for c in satellite_visits.keys() if c]
    if not active_bnums and not sat_cards:
        return []

    base_sql = (
        "SELECT b.borrowernumber, b.cardnumber, b.firstname, b.surname, b.categorycode, "
        "b.branchcode, b.dateenrolled, ap.attribute, au.attribute, af.attribute "
        "FROM borrowers b "
        "LEFT JOIN borrower_attributes ap ON b.borrowernumber = ap.borrowernumber AND ap.code = 'PRODI' "
        "LEFT JOIN borrower_attributes au ON b.borrowernumber = au.borrowernumber AND au.code = 'UNIT' "
        "LEFT JOIN borrower_attributes af ON b.borrowernumber = af.borrowernumber AND af.code = 'FAKULTAS' "
        "WHERE "
    )

    patron_rows = {}
    chunk_size = 1000
    for idx in range(0, len(active_bnums), chunk_size):
        chunk = active_bnums[idx:idx + chunk_size]
        ph = ','.join(['%s'] * len(chunk))
        cursor.execute(base_sql + f"b.borrowernumber IN ({ph})", chunk)
        for r in cursor.fetchall():
            patron_rows[r[0]] = r

    seen_cards = {str(r[1]).strip().upper() for r in patron_rows.values() if r[1]}
    rem_cards = [c for c in sat_cards if c not in seen_cards]
    for idx in range(0, len(rem_cards), chunk_size):
        chunk = rem_cards[idx:idx + chunk_size]
        ph = ','.join(['%s'] * len(chunk))
        cursor.execute(base_sql + f"b.cardnumber IN ({ph})", chunk)
        for r in cursor.fetchall():
            patron_rows[r[0]] = r

    rows = []
    for bnum, r in patron_rows.items():
        v_cnt, b_cnt = stat_map.get(bnum, (0, 0))
        rows.append((r[0], r[1], r[2], r[3], r[4], r[5], r[6], v_cnt, b_cnt, r[7], r[8], r[9]))
    return rows


def get_live_members(date_from, date_to, search_q=None):
    """
    Executes a direct query to Koha using memory aggregations.
    Visit data is pulled from BOTH:
      1. koha_satellite.visitorhistory  (gate scanner — primary)
      2. koha.statistics                (circulation — secondary/fallback)
    Hasil di-cache agar semua worker & endpoint yang memanggil fungsi ini
    dalam satu periode tidak membebani database berulang kali.
    """
    # ── Cache layer ──────────────────────────────────────────────────────────
    config = LeaderboardConfig.get_config()
    show_librarians = config.show_librarians_in_leaderboard
    excluded_cards_set = config.get_excluded_cardnumbers_set()
    cache_key = "lm_" + hashlib.md5(
        f"{date_from}|{date_to}|{search_q or ''}|{show_librarians}|{config.excluded_cardnumbers}".encode()
    ).hexdigest()
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    # ─────────────────────────────────────────────────────────────────────────

    start_time = time.time()
    date_to_plus_1 = date_to + datetime.timedelta(days=1)

    # ── Step 1: Ambil data kunjungan dari Satellite (visitorhistory) ───────
    satellite_visits = _get_satellite_visits(date_from, date_to_plus_1)

    # ── Step 2: Ambil data dari Koha ──────────────────────────────────────
    with connections['koha'].cursor() as cursor:
        if search_q:
            q_clean = str(search_q).strip()
            params = [date_from, date_to_plus_1, date_from, date_to_plus_1, date_from, date_to_plus_1]
            sql = """
            SELECT
                b.borrowernumber, b.cardnumber, b.firstname, b.surname, b.categorycode, b.branchcode, b.dateenrolled,
                IFNULL(v.visit_count, 0) as visit_count,
                IFNULL(i.issue_count, 0) + IFNULL(oi.old_issue_count, 0) as borrow_count,
                ap.attribute as prodi_attr,
                au.attribute as unit_attr,
                af.attribute as fak_attr
            FROM borrowers b
            LEFT JOIN borrower_attributes ap ON b.borrowernumber = ap.borrowernumber AND ap.code = 'PRODI'
            LEFT JOIN borrower_attributes au ON b.borrowernumber = au.borrowernumber AND au.code = 'UNIT'
            LEFT JOIN borrower_attributes af ON b.borrowernumber = af.borrowernumber AND af.code = 'FAKULTAS'
            LEFT JOIN (
                SELECT borrowernumber, COUNT(DISTINCT DATE(datetime)) as visit_count 
                FROM statistics 
                WHERE datetime >= %s AND datetime < %s AND type IN ('issue', 'localuse', 'return') 
                GROUP BY borrowernumber
            ) v ON b.borrowernumber = v.borrowernumber
            LEFT JOIN (
                SELECT borrowernumber, COUNT(*) as issue_count 
                FROM issues 
                WHERE issuedate >= %s AND issuedate < %s 
                GROUP BY borrowernumber
            ) i ON b.borrowernumber = i.borrowernumber
            LEFT JOIN (
                SELECT borrowernumber, COUNT(*) as old_issue_count 
                FROM old_issues 
                WHERE issuedate >= %s AND issuedate < %s 
                GROUP BY borrowernumber
            ) oi ON b.borrowernumber = oi.borrowernumber
            WHERE b.firstname LIKE %s OR b.surname LIKE %s OR b.cardnumber LIKE %s
            """
            qs = f"%{q_clean}%"
            params.extend([qs, qs, qs])
            cursor.execute(sql, params)
            rows = cursor.fetchall()
        else:
            rows = _fetch_active_koha_rows(cursor, date_from, date_to_plus_1, satellite_visits)

    duration = round((time.time() - start_time) * 1000, 2)
    
    # Log cold full-table Koha queries (avoid write amplification on every search)
    if not search_q:
        try:
            SystemLog.objects.create(
                action="Koha Live Query (Members)",
                duration_ms=duration,
                details=f"Fetched {len(rows)} active rows from Koha. Date range: {date_from} to {date_to}"
            )
        except Exception:
            pass

    members = []
    auth_maps = _get_koha_auth_maps()
    
    # Dynamic Point Policies
    try:
        vp_policy = PointPolicy.objects.filter(action_type='visit', is_active=True).first()
        bp_policy = PointPolicy.objects.filter(action_type='borrow', is_active=True).first()
        v_mult = vp_policy.points if vp_policy else 2
        b_mult = bp_policy.points if bp_policy else 5
    except Exception:
        v_mult, b_mult = 2, 5
        
    # Dynamic Badge Rules
    try:
        all_badges = list(BadgeRule.objects.all())
    except Exception:
        all_badges = []
        
    # Dynamic Level Tiers
    try:
        tiers = list(LevelTier.objects.all().order_by('min_xp'))
    except Exception:
        tiers = []
        
    # Manual Points from Transactions & Accurate Attended Seminar Count (strictly within [date_from, date_to])
    try:
        from django.db.models import Sum, Q
        from django.utils import timezone as dj_tz
        from .models import SeminarRegistration

        pt_qs = PointTransaction.objects.filter(
            created_at__date__gte=date_from,
            created_at__date__lte=date_to,
        ).values('cardnumber', 'transaction_type').annotate(total=Sum('amount'))
        local_earned = {}
        local_redeemed = {}
        seminar_counts = {}
        for item in pt_qs:
            cnum = str(item['cardnumber'] or '').strip().upper()
            if not cnum:
                continue

            amt = item['total'] or 0
            ttype = item['transaction_type']

            if cnum not in local_earned:
                local_earned[cnum] = 0
            if cnum not in local_redeemed:
                local_redeemed[cnum] = 0

            if ttype == 'redeem':
                # Negative deductions add positive spent; positive refunds subtract spent
                local_redeemed[cnum] += -amt
            elif amt < 0:
                local_redeemed[cnum] += abs(amt)
            elif amt > 0:
                local_earned[cnum] += amt

        for cnum in local_redeemed:
            local_redeemed[cnum] = max(0, local_redeemed[cnum])

        # Count distinct attended seminars from SeminarRegistration first
        seen_seminars = set()
        att_regs = (
            SeminarRegistration.objects
            .filter(status='attended')
            .filter(
                Q(attended_at__date__gte=date_from, attended_at__date__lte=date_to)
                | Q(attended_at__isnull=True, registered_at__date__gte=date_from, registered_at__date__lte=date_to)
            )
            .select_related('seminar')
            .values_list('member_id', 'seminar_id', 'seminar__title')
        )
        for mid_raw, sem_id, sem_title in att_regs:
            cnum = str(mid_raw or '').strip().upper()
            if not cnum or not sem_id:
                continue
            key = (cnum, str(sem_title or '').strip().lower() or f'#{sem_id}')
            if key not in seen_seminars:
                seen_seminars.add(key)
                seminar_counts[cnum] = seminar_counts.get(cnum, 0) + 1

        # Add standalone seminar PointTransactions (manual upload without Seminar FK or custom scripts),
        # excluding registration entries and 0-XP no-ops.
        sem_txs = (
            PointTransaction.objects
            .filter(
                transaction_type='seminar',
                amount__gt=0,
                created_at__date__gte=date_from,
                created_at__date__lte=date_to,
            )
            .exclude(description__startswith='Pendaftaran Seminar')
            .values_list('cardnumber', 'description', 'id')
        )
        for mid_raw, desc, tx_id in sem_txs:
            cnum = str(mid_raw or '').strip().upper()
            if not cnum:
                continue
            raw_desc = str(desc or '').strip()
            event_name = raw_desc
            for prefix in ('Kehadiran Seminar (Admin):', 'Kehadiran Seminar:', 'Peserta Seminar:'):
                if raw_desc.startswith(prefix):
                    event_name = raw_desc[len(prefix):].strip()
                    break
            key = (cnum, event_name.lower() or f'tx#{tx_id}')
            if key not in seen_seminars:
                seen_seminars.add(key)
                seminar_counts[cnum] = seminar_counts.get(cnum, 0) + 1
    except Exception:
        local_earned = {}
        local_redeemed = {}
        seminar_counts = {}

    for row in rows:
        borrowernumber, card, fname, sname, cat, branch, enrolled, v_cnt, b_cnt, prodi_attr, unit_attr, fak_attr = row
        v_cnt = v_cnt or 0
        b_cnt = b_cnt or 0

        # Kunjungan fisik: Ambil dari Gate Scanner (visitorhistory) sebagai sumber utama
        # Fallback ke transaksi sirkulasi (distinct hari) jika tidak ada data gate scan
        card_str = str(card).strip().upper() if card else ''
        sat_v_cnt = satellite_visits.get(card_str, 0)
        v_cnt = sat_v_cnt if sat_v_cnt > 0 else v_cnt

        full_name = f"{(fname or '').strip()} {(sname or '').strip()}".strip() or str(card)
        role = _get_role_from_category(cat)
        
        if role == 'unknown':
            continue
            
        # Pengecualian (Exclude) untuk akun Statistical / Admin
        name_upper = full_name.upper()
        cat_upper = (cat or '').upper()
        if 'STATISTICAL' in name_upper or 'ADMIN' in name_upper or 'STAT' in cat_upper:
            continue

        # Pengecualian Staf Perpustakaan & Kartu Tertentu dari Leaderboard Publik
        if not search_q:
            if not show_librarians and cat_upper == 'LIBRARIAN':
                continue
            if card_str in excluded_cards_set:
                continue
            
        # Pencocokan Prodi / Unit / Fakultas dari Koha
        p_code = (prodi_attr or '').strip().upper()
        u_code = (unit_attr or '').strip().upper()
        f_code = (fak_attr or '').strip().upper()

        faculty = ''
        if p_code and ('PRODI', p_code) in auth_maps:
            faculty = auth_maps[('PRODI', p_code)]
        elif u_code and ('UNIT', u_code) in auth_maps:
            faculty = auth_maps[('UNIT', u_code)]
        elif f_code and ('FAKULTAS', f_code) in auth_maps:
            faculty = auth_maps[('FAKULTAS', f_code)]

        # Fallback 1: NIM 4-character prefix match (e.g. D100220211 -> D100 -> FT/ S1 Teknik Sipil)
        if not faculty and card_str and len(card_str) >= 4:
            prefix_4 = card_str[:4].upper()
            if ('PRODI', prefix_4) in auth_maps:
                faculty = auth_maps[('PRODI', prefix_4)]
            elif len(card_str) >= 1:
                prefix_1 = card_str[0].upper()
                if ('FAKULTAS', prefix_1) in auth_maps:
                    faculty = auth_maps[('FAKULTAS', prefix_1)]

        # Fallback 2: Staff / Category description or Branchcode
        if not faculty:
            cat_code = (cat or '').strip().upper()
            if ('CAT', cat_code) in auth_maps:
                cat_desc = auth_maps[('CAT', cat_code)]
                if cat_desc not in ['Mahasiswa S1/D3', 'Mahasiswa Pasca Sarjana/Profesi']:
                    faculty = cat_desc
            if not faculty:
                faculty = _get_faculty_name(branch)

        year_enrolled = enrolled.year if hasattr(enrolled, 'year') else ''
        sub = f"{faculty} · {year_enrolled}" if (faculty and year_enrolled) else (faculty or "")
        
        visit_points = v_cnt * v_mult
        borrow_points = b_cnt * b_mult
        earned_pt = local_earned.get(card_str, 0)
        redeemed_pt = local_redeemed.get(card_str, 0)

        # Model B1: Gross XP (Klasemen) vs Available XP (Saldo Belanja Siap Ditukar)
        total_p = visit_points + borrow_points + earned_pt
        available_p = max(0, total_p - redeemed_pt)

        # Only include active people with > 0 XP in the selected period (unless explicitly searching)
        if total_p <= 0 and not search_q:
            continue

        # Calculate live badges dynamically!
        badges = []
        for br in all_badges:
            if br.criteria_type == 'visits_week' and v_cnt >= br.min_value:
                badges.append({'id': br.id_code, 'name': br.name, 'icon': br.icon, 'color': br.color, 'desc': br.desc, 'image_url': br.image_url})
            elif br.criteria_type == 'borrows_semester' and b_cnt >= br.min_value:
                badges.append({'id': br.id_code, 'name': br.name, 'icon': br.icon, 'color': br.color, 'desc': br.desc, 'image_url': br.image_url})
        s_cnt = seminar_counts.get(card_str, 0)

        # Calculate level dynamically based on total_p
        member_level = {'name': 'Visitor', 'level_num': 1, 'current_xp': total_p, 'min_xp': 0, 'max_xp': 100, 'progress_perc': 0, 'color': '#95a5a6'}
        if tiers:
            found = False
            for tier in tiers:
                if tier.max_xp is None or total_p <= tier.max_xp:
                    progress = 100
                    if tier.max_xp is not None:
                        denom = max(1, tier.max_xp - tier.min_xp)
                        progress = int(((total_p - tier.min_xp) / denom) * 100)
                    member_level = {
                        'name': tier.name,
                        'level_num': tier.level_num,
                        'current_xp': total_p,
                        'min_xp': tier.min_xp,
                        'max_xp': tier.max_xp if tier.max_xp is not None else total_p,
                        'progress_perc': min(100, progress),
                        'color': tier.color
                    }
                    found = True
                    break
            if not found:
                highest = tiers[-1]
                member_level = {
                    'name': highest.name, 'level_num': highest.level_num, 'current_xp': total_p, 
                    'min_xp': highest.min_xp, 'max_xp': total_p, 'progress_perc': 100, 'color': highest.color
                }

        members.append({
            'id': str(card),
            'borrowernumber': borrowernumber,
            'name': full_name,
            'role': role,
            'categorycode': cat_upper,
            'faculty': faculty,
            'faculty_color': _get_faculty_color(branch),
            'initials': _format_initials(full_name),
            'visits': total_p, # used as total points rendering in JS
            'books': b_cnt,
            'streak': 0, # Cannot calculate streak reliably without querying specific dates
            'sub': sub,
            'badges': badges,
            'level': member_level,
            'total_p': total_p,
            'available_p': available_p,
            'redeemed_p': redeemed_pt,
            'v_cnt': v_cnt,
            'b_cnt': b_cnt,
            's_cnt': s_cnt
        })
        
    # Also merge local Member records who earned PointTransaction XP in [date_from, date_to]
    # even if they had no Koha borrow/visit row in this period
    try:
        from .models import Member
        seen_cards = {str(m.get('id', '')).strip().upper() for m in members}
        extra_cards = [c for c, amt in local_earned.items() if amt > 0 and c not in seen_cards]
        if extra_cards:
            q_lower = (search_q or '').strip().lower()
            for lm in Member.objects.select_related('faculty').filter(member_id__in=extra_cards):
                c_up = (lm.member_id or '').strip().upper()
                if not c_up or c_up in seen_cards or c_up in excluded_cards:
                    continue
                if exclude_librarians and lm.role == 'staff' and 'PERPUSTAKAAN' in (lm.department or '').upper():
                    continue
                if q_lower and q_lower not in (lm.name or '').lower() and q_lower not in c_up.lower():
                    continue
                earned_pt = local_earned.get(c_up, 0)
                redeemed_pt = local_redeemed.get(c_up, 0)
                total_p = earned_pt
                available_p = max(0, total_p - redeemed_pt)
                if total_p <= 0 and not search_q:
                    continue
                fac_name = lm.faculty.name if lm.faculty else (lm.department or '')
                member_level = {'name': 'Visitor', 'level_num': 1, 'current_xp': total_p, 'min_xp': 0, 'max_xp': 100, 'progress_perc': 0, 'color': '#95a5a6'}
                if tiers:
                    for tier in tiers:
                        if tier.max_xp is None or total_p <= tier.max_xp:
                            denom = max(1, (tier.max_xp or total_p) - tier.min_xp) if tier.max_xp is not None else 1
                            prog = int(((total_p - tier.min_xp) / denom) * 100) if tier.max_xp is not None else 100
                            member_level = {
                                'name': tier.name, 'level_num': tier.level_num, 'current_xp': total_p,
                                'min_xp': tier.min_xp, 'max_xp': tier.max_xp if tier.max_xp is not None else total_p,
                                'progress_perc': min(100, max(0, prog)), 'color': tier.color,
                            }
                            break
                seen_cards.add(c_up)
                members.append({
                    'id': lm.member_id,
                    'borrowernumber': None,
                    'name': lm.name,
                    'role': lm.role,
                    'categorycode': lm.role.upper(),
                    'faculty': fac_name,
                    'faculty_color': '#2F3185',
                    'initials': _format_initials(lm.name),
                    'visits': total_p,
                    'books': 0,
                    'streak': 0,
                    'sub': fac_name,
                    'badges': [],
                    'level': member_level,
                    'total_p': total_p,
                    'available_p': available_p,
                    'redeemed_p': redeemed_pt,
                    'v_cnt': 0,
                    'b_cnt': 0,
                    's_cnt': seminar_counts.get(c_up, 0),
                })
    except Exception:
        pass

    # Sort members by total points descending
    members.sort(key=lambda x: x['total_p'], reverse=True)
    
    # Assign Library Legend to top 10
    for i, m in enumerate(members[:10]):
        if m['total_p'] > 0:
            m['badges'].insert(0, {'id': 'library_legend', 'name': 'Library Legend', 'icon': '🥇', 'color': '#f1c40f', 'desc': 'Top 10 Klasemen!', 'image_url': '/static/img/badges/top 10 leaderboard.png'})
            m['rank'] = i + 1

    # Simpan ke cache 5 menit
    cache.set(cache_key, members, 300)
    return members

def _find_cached_live_member(date_from, date_to, card_clean):
    """Look up a member from the shared full-period lm_* cache before hitting Koha."""
    config = LeaderboardConfig.get_config()
    full_key = "lm_" + hashlib.md5(
        f"{date_from}|{date_to}||{config.show_librarians_in_leaderboard}|{config.excluded_cardnumbers}".encode()
    ).hexdigest()
    cached_all = cache.get(full_key)
    if not cached_all:
        return None
    return next((m for m in cached_all if str(m.get('id', '')).strip().upper() == card_clean), None)


def get_live_member_detail(cardnumber, date_from, date_to):
    """
    Get full detail + recent checkout history for a specific patron
    """
    card_clean = str(cardnumber).strip().upper()
    matched = _find_cached_live_member(date_from, date_to, card_clean)
    if not matched:
        members = get_live_members(date_from, date_to, search_q=cardnumber)
        if not members:
            return None
        matched = next((m for m in members if str(m['id']).strip().upper() == card_clean), members[0])
    member = dict(matched)

    config = LeaderboardConfig.get_config()
    wallet_from = LeaderboardConfig.get_active_wallet_reset_date()
    today = datetime.date.today()

    if date_from != wallet_from or date_to != today:
        wallet_member = _find_cached_live_member(wallet_from, today, card_clean)
        if not wallet_member:
            wallet_members = get_live_members(wallet_from, today, search_q=cardnumber)
            if wallet_members:
                wallet_member = next(
                    (m for m in wallet_members if str(m['id']).strip().upper() == card_clean),
                    wallet_members[0],
                )
        if wallet_member:
            member['available_p'] = wallet_member['available_p']
            member['redeemed_p'] = wallet_member['redeemed_p']

    member['leaderboard_reset_date'] = date_from.isoformat()
    member['wallet_reset_date'] = wallet_from.isoformat()
    member['wallet_reset_mode'] = config.wallet_reset_mode

    borrowernumber = member['borrowernumber']
    
    # Get recent borrowing history
    sql = """
        SELECT it.title, i.issuedate, i.date_due, 'borrowed' as status
        FROM issues i
        JOIN items im ON i.itemnumber = im.itemnumber JOIN biblio it ON im.biblionumber = it.biblionumber
        WHERE i.borrowernumber = %s
        UNION ALL
        SELECT it.title, oi.issuedate, oi.date_due, 'returned' as status
        FROM old_issues oi
        JOIN items im ON oi.itemnumber = im.itemnumber JOIN biblio it ON im.biblionumber = it.biblionumber
        WHERE oi.borrowernumber = %s
        ORDER BY issuedate DESC
        LIMIT 5
    """
    
    with connections['koha'].cursor() as cursor:
        cursor.execute(sql, [borrowernumber, borrowernumber])
        history_rows = cursor.fetchall()
        
    recent_borrows = []
    for title, issuedate, date_due, status in history_rows:
        dt = issuedate.strftime('%d %b %Y') if hasattr(issuedate, 'strftime') else str(issuedate)
        
        # Check overdue live
        if status == 'borrowed' and date_due:
            date_due_obj = date_due.date() if hasattr(date_due, 'date') else date_due
            if date_due_obj < datetime.date.today():
                status = 'overdue'
                
        recent_borrows.append({
            'title': (title or 'Unknown Book')[:40],
            'date': dt,
            'status': status
        })
        
    member['recent_borrows'] = recent_borrows
    member['visits_range'] = member['v_cnt']
    member['visits_total'] = member['v_cnt']
    member['books_range'] = member['b_cnt']
    member['books_total'] = member['b_cnt']
    
    return member

def get_live_faculties_stats(date_from, date_to):
    date_to_plus_1 = date_to + datetime.timedelta(days=1)
    
    # Dynamically find branches that have activity
    sql_visitors = """
        SELECT b.branchcode, COUNT(*) as visitors
        FROM statistics s JOIN borrowers b ON s.borrowernumber = b.borrowernumber 
        WHERE s.datetime >= %s AND s.datetime < %s AND s.type IN ('issue', 'localuse', 'return')
        GROUP BY b.branchcode
    """
    sql_books = """
        SELECT b.branchcode, COUNT(*) as books
        FROM issues i JOIN borrowers b ON i.borrowernumber = b.borrowernumber 
        WHERE i.issuedate >= %s AND i.issuedate < %s
        GROUP BY b.branchcode
    """
    
    with connections['koha'].cursor() as cursor:
        cursor.execute(sql_visitors, [date_from, date_to_plus_1])
        visit_rows = cursor.fetchall()
        
        cursor.execute(sql_books, [date_from, date_to_plus_1])
        book_rows = cursor.fetchall()

    branch_stats = {}
    for bcode, v in visit_rows:
        branch_stats[bcode] = {'visitors': v, 'books': 0}
    for bcode, b_cnt in book_rows:
        if bcode not in branch_stats: branch_stats[bcode] = {'visitors': 0, 'books': 0}
        branch_stats[bcode]['books'] += b_cnt
        
    stats = []
    # Try fetching real branch names from branches table
    branch_names = getattr(settings, 'KOHA_BRANCH_FACULTY_MAP', {})
    if not branch_names:
        try:
            with connections['koha'].cursor() as cursor:
                cursor.execute("SELECT branchcode, branchname FROM branches")
                branch_names = dict(cursor.fetchall())
        except Exception:
            pass
            
    for bcode, data in branch_stats.items():
        name = branch_names.get(bcode, bcode)
        
        # User requested to omit 'Pusat' (meaning main library general staff/students) as a faculty rank
        if not bcode or name.upper() == 'PUSAT':
            continue
            
        stats.append({
            'name': name,
            'code': bcode,
            'color': _get_faculty_color(bcode),
            'visitors': data['visitors'],
            'books': data['books']
        })
        
    stats.sort(key=lambda x: x['visitors'], reverse=True)
    return stats

def get_live_books_stats(date_from, date_to):
    date_to_plus_1 = date_to + datetime.timedelta(days=1)
    sql = """
    SELECT it.title, it.author, IFNULL(bi.itemtype, 'General'), 
           COUNT(*) as borrow_count 
    FROM issues i 
    JOIN items im ON i.itemnumber = im.itemnumber 
    JOIN biblio it ON im.biblionumber = it.biblionumber 
    LEFT JOIN biblioitems bi ON it.biblionumber = bi.biblionumber
    WHERE i.issuedate >= %s AND i.issuedate < %s
    GROUP BY it.biblionumber, it.title, it.author, bi.itemtype
    ORDER BY borrow_count DESC
    LIMIT 10
    """
    
    with connections['koha'].cursor() as cursor:
        cursor.execute(sql, [date_from, date_to_plus_1])
        rows = cursor.fetchall()
        
    books = []
    for i, (title, author, category, count) in enumerate(rows):
        books.append({
            'rank': i + 1,
            'title': (title or 'Unknown')[:100],
            'author': (author or 'Unknown')[:100],
            'category': category,
            'faculty': 'All Facilities',
            'borrows': count
        })
        
    return books


def get_live_daily_visits(date_from, date_to, live_members, is_filtered=False):
    """
    Calculate daily visits (Monday to Sunday) using real data from:
      1. koha_satellite.visitorhistory (primary gate scan logs)
      2. koha.statistics (fallback circulation logs)
    Returns a list of 7 integers representing visits from Senin (Index 0) to Minggu (Index 6).
    """
    import pymysql
    date_to_plus_1 = date_to + datetime.timedelta(days=1)
    
    daily_counts = [0] * 7 # Index 0=Senin, ..., 6=Minggu
    
    if not live_members and is_filtered:
        return daily_counts
        
    # Koha statistics query
    koha_sql = """
        SELECT DAYOFWEEK(datetime) as dow, COUNT(*) as cnt
        FROM statistics
        WHERE datetime >= %s AND datetime < %s
          AND type IN ('issue', 'localuse', 'return')
    """
    koha_params = [date_from, date_to_plus_1]
    
    # Satellite visitorhistory query
    sat_sql = """
        SELECT DAYOFWEEK(visittime) as dow, COUNT(*) as cnt
        FROM visitorhistory
        WHERE visittime >= %s AND visittime < %s
    """
    sat_params = [date_from, date_to_plus_1]
    
    # If filtered by search query and the list is not too large
    if is_filtered and len(live_members) < 2000:
        bnums = [m['borrowernumber'] for m in live_members if m.get('borrowernumber')]
        cards = [m['id'] for m in live_members if m.get('id')]
        
        if bnums:
            koha_sql += " AND borrowernumber IN ({})".format(",".join(["%s"] * len(bnums)))
            koha_params.extend(bnums)
        else:
            koha_sql += " AND 1=0"
            
        if cards:
            sat_sql += " AND cardnumber IN ({})".format(",".join(["%s"] * len(cards)))
            sat_params.extend(cards)
        else:
            sat_sql += " AND 1=0"
            
    koha_sql += " GROUP BY dow"
    sat_sql += " GROUP BY dow"
    
    # Run Koha query
    koha_result = {}
    try:
        with connections['koha'].cursor() as cursor:
            cursor.execute(koha_sql, koha_params)
            koha_result = {row[0]: row[1] for row in cursor.fetchall()}
    except Exception:
        pass
        
    # Run Satellite query
    sat_result = {}
    try:
        db = settings.DATABASES.get('satellite', {})
        conn = pymysql.connect(
            host=db.get('HOST', '10.12.0.7'),
            user=db.get('USER', 'pilot_satellite'),
            password=db.get('PASSWORD', ''),
            database=db.get('NAME', 'koha_satellite'),
            port=int(db.get('PORT', 3306)),
            charset='utf8mb4',
            connect_timeout=5,
        )
        with conn.cursor() as cursor:
            cursor.execute(sat_sql, sat_params)
            sat_result = {row[0]: row[1] for row in cursor.fetchall()}
        conn.close()
    except Exception:
        pass
        
    # Combine results: take the max of gate scans or statistics for each day of the week
    for dow in range(1, 8):
        k_val = koha_result.get(dow, 0)
        s_val = sat_result.get(dow, 0)
        max_val = max(k_val, s_val)
        
        idx = (dow - 2) % 7
        daily_counts[idx] = max_val
        
    return daily_counts

def get_patron_category(cardnumber):
    """Mengambil categorycode dari tabel borrowers Koha berdasarkan cardnumber."""
    if not cardnumber:
        return ''
    try:
        with connections['koha'].cursor() as cursor:
            cursor.execute("SELECT categorycode FROM borrowers WHERE cardnumber = %s LIMIT 1", [str(cardnumber).strip()])
            row = cursor.fetchone()
            if row and row[0]:
                return row[0].strip().upper()
    except Exception:
        pass
    return ''

