import io

from django.http import HttpResponse
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .koha_utils import (
    get_live_books_stats,
    get_live_faculties_stats,
    get_live_members,
)


def _split_members_by_role(date_from, date_to):
    """Fetch live Koha + local PointTransaction rankings grouped by role."""
    members = get_live_members(date_from, date_to)
    grouped = {'student': [], 'lecturer': [], 'staff': []}
    for m in members:
        role = m.get('role')
        if role in grouped:
            grouped[role].append(m)
    return grouped


def _member_rows(items):
    return [
        (
            i + 1,
            m['id'],
            m['name'],
            m.get('faculty') or '-',
            m.get('total_p', 0),
            m.get('v_cnt', 0),
            m.get('b_cnt', 0),
            m.get('s_cnt', 0),
            (m.get('level') or {}).get('name', '-'),
        )
        for i, m in enumerate(items)
    ]


def _write_styled_sheet(ws, title, subtitle, data_rows, headers, col_widths, fill):
    header_font = Font(name='Calibri', bold=True, color='FFFFFF', size=11)
    center = Alignment(horizontal='center', vertical='center')
    thin = Border(
        left=Side(style='thin', color='dddddd'),
        right=Side(style='thin', color='dddddd'),
        top=Side(style='thin', color='dddddd'),
        bottom=Side(style='thin', color='dddddd'),
    )

    ws.merge_cells(f'A1:{get_column_letter(len(headers))}1')
    title_cell = ws.cell(row=1, column=1, value=title)
    title_cell.font = Font(name='Calibri', bold=True, size=14, color='FFFFFF')
    title_cell.fill = fill
    title_cell.alignment = center
    ws.row_dimensions[1].height = 30

    ws.merge_cells(f'A2:{get_column_letter(len(headers))}2')
    date_cell = ws.cell(row=2, column=1, value=subtitle)
    date_cell.font = Font(name='Calibri', italic=True, size=10, color='888888')
    date_cell.alignment = center
    ws.row_dimensions[2].height = 18

    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=3, column=col, value=header)
        cell.font = header_font
        cell.fill = fill
        cell.alignment = center
        cell.border = thin
    ws.row_dimensions[3].height = 22

    for row_num, row_data in enumerate(data_rows, 4):
        for col, val in enumerate(row_data, 1):
            cell = ws.cell(row=row_num, column=col, value=val)
            cell.font = Font(name='Calibri', size=10)
            cell.alignment = Alignment(horizontal='center', vertical='center')
            cell.border = thin
            if row_num % 2 == 0:
                cell.fill = PatternFill('solid', fgColor='f8f8ff')

    for col, width in enumerate(col_widths, 1):
        ws.column_dimensions[get_column_letter(col)].width = width


# ─────────────── EXCEL ───────────────

def export_excel_response(date_from, date_to):
    wb = openpyxl.Workbook()

    header_fill_blue = PatternFill('solid', fgColor='2F3185')
    header_fill_green = PatternFill('solid', fgColor='047857')
    header_fill_orange = PatternFill('solid', fgColor='B45309')
    header_fill_purple = PatternFill('solid', fgColor='6D28D9')
    header_fill_dark = PatternFill('solid', fgColor='1E293B')
    period_label = f'Period: {date_from} to {date_to}'

    grouped = _split_members_by_role(date_from, date_to)
    books = get_live_books_stats(date_from, date_to)
    faculties = get_live_faculties_stats(date_from, date_to)

    member_headers = ['#', 'ID', 'Name', 'Faculty / Unit', 'Total XP', 'Visits', 'Books', 'Seminar', 'Level']
    member_widths = [5, 14, 28, 28, 11, 10, 10, 10, 16]

    ws_s = wb.active
    ws_s.title = 'Students'
    _write_styled_sheet(ws_s, 'Student Leaderboard', period_label, _member_rows(grouped['student']), member_headers, member_widths, header_fill_blue)

    ws_l = wb.create_sheet('Lecturers')
    _write_styled_sheet(ws_l, 'Lecturer Leaderboard', period_label, _member_rows(grouped['lecturer']), member_headers, member_widths, header_fill_green)

    ws_st = wb.create_sheet('Staff')
    _write_styled_sheet(ws_st, 'Staff Leaderboard', period_label, _member_rows(grouped['staff']), member_headers, member_widths, header_fill_orange)

    ws_b = wb.create_sheet('Books')
    b_rows = [
        (i + 1, bk['title'], bk['author'], bk['category'], bk['borrows'])
        for i, bk in enumerate(books)
    ]
    _write_styled_sheet(
        ws_b,
        'Most Borrowed Books (Live Koha)',
        period_label,
        b_rows,
        ['#', 'Title', 'Author', 'Category', 'Borrows'],
        [5, 44, 28, 16, 10],
        header_fill_purple,
    )

    ws_f = wb.create_sheet('Faculties')
    f_rows = [
        (i + 1, f['name'], f['code'], f['visitors'], f['books'])
        for i, f in enumerate(faculties)
    ]
    _write_styled_sheet(
        ws_f,
        'Faculty Rankings (Live Koha)',
        period_label,
        f_rows,
        ['#', 'Faculty', 'Code', 'Circulation Logs', 'Books Borrowed'],
        [5, 34, 10, 16, 18],
        header_fill_dark,
    )

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    filename = f'LibraryRank_{date_from}_to_{date_to}.xlsx'
    response = HttpResponse(
        buf.read(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


def export_seminar_registrations_excel(queryset, filename_label='Peserta_Seminar', sheet_subtitle=None):
    """Export SeminarRegistration queryset to a formatted Excel (.xlsx) report."""
    from django.utils import timezone
    from .cert_utils import resolve_koha_borrowers_bulk
    from .models import Member

    regs = list(queryset.select_related('seminar'))
    ids = list({str(r.member_id or '').strip().upper() for r in regs if str(r.member_id or '').strip()})
    local_map = {
        m.member_id.strip().upper(): m
        for m in Member.objects.filter(member_id__in=ids)
    }
    koha_map = resolve_koha_borrowers_bulk(ids) if ids else {}

    rows = []
    for idx, reg in enumerate(regs, 1):
        key = str(reg.member_id or '').strip().upper()
        local_mem = local_map.get(key)
        koha_name, koha_email = koha_map.get(key, (None, None))
        display_name = koha_name or (local_mem.name if local_mem else '-')

        raw_email = (reg.email or '').strip()
        if reg.email_manual and raw_email:
            active_email = raw_email
            email_src = 'Manual'
        elif koha_email:
            active_email = koha_email
            email_src = 'Koha'
        elif raw_email and raw_email.lower() != f"{key.lower()}@student.ums.ac.id":
            active_email = raw_email
            email_src = 'Daftar'
        else:
            active_email = '-'
            email_src = '-'

        sem_date = timezone.localtime(reg.seminar.date).strftime('%d %b %Y %H:%M') if reg.seminar and reg.seminar.date else '-'
        reg_dt = timezone.localtime(reg.registered_at).strftime('%d %b %Y %H:%M') if reg.registered_at else '-'
        att_dt = timezone.localtime(reg.attended_at).strftime('%d %b %Y %H:%M') if reg.attended_at else '-'
        sent_dt = timezone.localtime(reg.certificate_sent_at).strftime('%d %b %Y %H:%M') if reg.certificate_sent_at else 'Belum Dikirim'

        rows.append((
            idx,
            key,
            display_name,
            reg.seminar.title if reg.seminar else '-',
            sem_date,
            active_email,
            email_src,
            'Hadir' if reg.status == 'attended' else 'Terdaftar',
            reg_dt,
            att_dt,
            reg.certificate_number or '-',
            sent_dt,
        ))

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Peserta Seminar'
    headers = [
        'No', 'NIM / ID', 'Nama Peserta', 'Kegiatan / Seminar', 'Waktu Acara',
        'Email Aktif', 'Sumber Email', 'Status', 'Waktu Daftar', 'Waktu Hadir',
        'Nomor Sertifikat', 'Status Email Sertifikat',
    ]
    widths = [5, 16, 28, 34, 18, 28, 12, 12, 18, 18, 26, 20]
    subtitle = sheet_subtitle or f"Total {len(rows)} peserta (Diekspor {timezone.localtime().strftime('%d %b %Y %H:%M')})"
    _write_styled_sheet(
        ws,
        f"Rekap Peserta: {filename_label}",
        subtitle,
        rows,
        headers,
        widths,
        PatternFill('solid', fgColor='2F3185'),
    )

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    safe_slug = ''.join(c if (c.isalnum() or c in ('_', '-')) else '_' for c in str(filename_label or 'Peserta_Seminar')).strip('_')[:50] or 'Peserta_Seminar'
    response = HttpResponse(
        buf.read(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="Peserta_{safe_slug}.xlsx"'
    return response


# ─────────────── PDF ───────────────

def export_pdf_response(date_from, date_to):
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        rightMargin=1.5 * cm,
        leftMargin=1.5 * cm,
        topMargin=2 * cm,
        bottomMargin=2 * cm,
    )

    title_style = ParagraphStyle(
        'Title',
        fontName='Helvetica-Bold',
        fontSize=20,
        textColor=colors.HexColor('#2F3185'),
        alignment=TA_CENTER,
        spaceAfter=6,
    )
    sub_style = ParagraphStyle(
        'Sub',
        fontName='Helvetica',
        fontSize=10,
        textColor=colors.HexColor('#64748B'),
        alignment=TA_CENTER,
        spaceAfter=18,
    )
    section_style = ParagraphStyle(
        'Section',
        fontName='Helvetica-Bold',
        fontSize=12,
        textColor=colors.HexColor('#0F172A'),
        spaceAfter=8,
        spaceBefore=14,
    )

    NAVY = colors.HexColor('#2F3185')
    GREEN = colors.HexColor('#047857')
    ORANGE = colors.HexColor('#B45309')
    GOLD = colors.HexColor('#D97706')
    TEXT = colors.HexColor('#0F172A')
    SURFACE = colors.HexColor('#FFFFFF')
    ROW_ALT = colors.HexColor('#F8FAFC')
    BORDER = colors.HexColor('#E5E7EB')
    WHITE = colors.HexColor('#FFFFFF')

    def make_table(headers, rows, header_color):
        safe_rows = rows if rows else [['-' if idx == 0 else ('No data' if idx == 1 else '') for idx in range(len(headers))]]
        table_data = [headers] + safe_rows
        t = Table(table_data, repeatRows=1)
        style_cmds = [
            ('BACKGROUND', (0, 0), (-1, 0), header_color),
            ('TEXTCOLOR', (0, 0), (-1, 0), WHITE),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, 0), 9),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('ROWHEIGHT', (0, 0), (-1, 0), 22),
            ('GRID', (0, 0), (-1, -1), 0.4, BORDER),
            ('BACKGROUND', (0, 1), (-1, -1), SURFACE),
            ('TEXTCOLOR', (0, 1), (-1, -1), TEXT),
            ('FONTNAME', (0, 1), (-1, -1), 'Helvetica'),
            ('FONTSIZE', (0, 1), (-1, -1), 8),
            ('ROWHEIGHT', (0, 1), (-1, -1), 18),
        ]
        if rows:
            for i in range(1, len(rows) + 1):
                if i % 2 == 0:
                    style_cmds.append(('BACKGROUND', (0, i), (-1, i), ROW_ALT))
                if i == 1:
                    style_cmds.append(('TEXTCOLOR', (0, i), (0, i), GOLD))
                    style_cmds.append(('FONTNAME', (0, i), (0, i), 'Helvetica-Bold'))
        t.setStyle(TableStyle(style_cmds))
        return t

    grouped = _split_members_by_role(date_from, date_to)
    books = get_live_books_stats(date_from, date_to)

    def pdf_member_rows(items, limit):
        return [
            [
                str(i + 1),
                str(m['id']),
                str(m['name'])[:32],
                str(m.get('faculty') or '-')[:28],
                f"{m.get('total_p', 0)} XP",
                str(m.get('v_cnt', 0)),
                str(m.get('b_cnt', 0)),
            ]
            for i, m in enumerate(items[:limit])
        ]

    story = [
        Paragraph('UMSLibrary Leaderboard', title_style),
        Paragraph(f'Period: {date_from} to {date_to}', sub_style),
        Paragraph('Student Rankings', section_style),
        make_table(['#', 'ID', 'Name', 'Faculty / Prodi', 'Total XP', 'Visits', 'Books'], pdf_member_rows(grouped['student'], 15), NAVY),
        Spacer(1, 0.4 * cm),
        Paragraph('Lecturer Rankings', section_style),
        make_table(['#', 'ID', 'Name', 'Faculty', 'Total XP', 'Visits', 'Books'], pdf_member_rows(grouped['lecturer'], 10), GREEN),
        Spacer(1, 0.4 * cm),
        Paragraph('Staff Rankings', section_style),
        make_table(['#', 'ID', 'Name', 'Unit / Dept', 'Total XP', 'Visits', 'Books'], pdf_member_rows(grouped['staff'], 10), ORANGE),
        Spacer(1, 0.4 * cm),
        Paragraph('Most Borrowed Books (Live Koha)', section_style),
        make_table(
            ['#', 'Title', 'Author', 'Category', 'Borrows'],
            [
                [str(i + 1), str(bk['title'])[:48], str(bk['author'])[:28], str(bk['category']), str(bk['borrows'])]
                for i, bk in enumerate(books[:10])
            ],
            GOLD,
        ),
    ]

    doc.build(story)
    buf.seek(0)
    filename = f'LibraryRank_{date_from}_to_{date_to}.pdf'
    response = HttpResponse(buf.read(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response
