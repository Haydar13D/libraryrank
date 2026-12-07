import os
import io
import logging
from PIL import Image, ImageDraw, ImageFont
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.mail import EmailMessage, get_connection
from django.db import connections
from django.utils import timezone

logger = logging.getLogger(__name__)

FONTS_DIR = os.path.join(os.path.dirname(__file__), 'fonts')


def _get_font(font_name, size):
    """
    Attempts to load a TrueType font from leaderboard/fonts/ or falls back.
    """
    font_path = os.path.join(FONTS_DIR, font_name)
    if os.path.exists(font_path):
        try:
            return ImageFont.truetype(font_path, size=size)
        except Exception as e:
            logger.warning(f"Failed to load font {font_path}: {e}")

    # Fallbacks in leaderboard/fonts
    for alt in ['arialbd.ttf', 'arial.ttf', 'timesbd.ttf', 'calibrib.ttf']:
        alt_path = os.path.join(FONTS_DIR, alt)
        if os.path.exists(alt_path):
            try:
                return ImageFont.truetype(alt_path, size=size)
            except Exception:
                pass

    return ImageFont.load_default()


def _hex_to_rgb(hex_str, default=(30, 41, 59)):
    """Converts a hex color code (#1e293b) to an RGB tuple."""
    if not hex_str:
        return default
    hex_clean = hex_str.strip().lstrip('#')
    if len(hex_clean) == 3:
        hex_clean = ''.join([c * 2 for c in hex_clean])
    if len(hex_clean) == 6:
        try:
            return tuple(int(hex_clean[i:i + 2], 16) for i in (0, 2, 4))
        except ValueError:
            pass
    return default


def _calc_centered_x(img_w, text_w, pos_x_pct):
    """Computes left X from a horizontal center percentage (0-100), clamped within canvas."""
    pct = max(0, min(100, 50 if pos_x_pct is None else int(pos_x_pct)))
    center_x = img_w * (pct / 100.0)
    raw_x = int(center_x - (text_w / 2.0))
    return max(0, min(max(0, img_w - text_w), raw_x))


def resolve_koha_borrower_contact(member_id):
    """Look up (full_name, primary_email) from Koha borrowers matched by NIM/UNIID."""
    key = str(member_id or '').strip().upper()
    if not key:
        return None, None

    try:
        with connections['koha'].cursor() as cursor:
            cursor.execute(
                """
                SELECT firstname, surname, email
                FROM borrowers
                WHERE UPPER(cardnumber) = %s OR UPPER(userid) = %s
                LIMIT 1
                """,
                [key, key],
            )
            row = cursor.fetchone()
    except Exception as e:
        logger.warning("Koha borrower lookup failed for %s: %s", key, e)
        return None, None

    if not row:
        return None, None

    first_name = str(row[0] or '').strip()
    last_name = str(row[1] or '').strip()
    full_name = f"{first_name} {last_name}".strip() or None
    email = str(row[2] or '').strip() or None
    return full_name, email


def resolve_koha_borrowers_bulk(member_ids):
    """Bulk-lookup Koha borrowers keyed by uppercase cardnumber or userid -> (full_name, email)."""
    keys = list({str(mid or '').strip().upper() for mid in (member_ids or []) if str(mid or '').strip()})
    if not keys:
        return {}

    placeholders = ','.join(['%s'] * len(keys))
    sql = (
        f"SELECT cardnumber, userid, firstname, surname, email "
        f"FROM borrowers "
        f"WHERE UPPER(cardnumber) IN ({placeholders}) OR UPPER(userid) IN ({placeholders})"
    )
    try:
        with connections['koha'].cursor() as cursor:
            cursor.execute(sql, keys + keys)
            rows = cursor.fetchall()
    except Exception as e:
        logger.warning("Koha bulk borrower lookup failed: %s", e)
        return {}

    result = {}
    for row in rows:
        card = str(row[0] or '').strip().upper()
        uid = str(row[1] or '').strip().upper()
        first_name = str(row[2] or '').strip()
        last_name = str(row[3] or '').strip()
        full_name = f"{first_name} {last_name}".strip() or None
        email = str(row[4] or '').strip() or None
        if card:
            result[card] = (full_name, email)
        if uid:
            result[uid] = (full_name, email)
    return result


def _resolve_participant_contact(registration, member_name=None):
    """Resolve participant display name (Koha firstname+surname preferred) and primary email."""
    from .models import Member

    key = str(registration.member_id or '').strip().upper()
    koha_name, koha_email = resolve_koha_borrower_contact(key)
    mem = Member.objects.filter(member_id__iexact=key).first()

    resolved_name = (
        (str(member_name).strip() if member_name else '')
        or koha_name
        or (mem.name.strip() if mem and mem.name else '')
        or key
    )

    fabricated = f"{key.lower()}@student.ums.ac.id"
    manual_email = str(registration.email or '').strip()
    if getattr(registration, 'email_manual', False) and manual_email:
        target_email = manual_email
    else:
        target_email = koha_email
        if not target_email:
            for candidate in (registration.email, getattr(mem, 'email', None)):
                cleaned = str(candidate or '').strip()
                if cleaned and cleaned.lower() != fabricated:
                    target_email = cleaned
                    break

    return resolved_name, target_email


def _render_qr_pil_image(target_url, box_size_px):
    """Render a crisp white-framed QR code PIL Image using ReportLab QrCodeWidget."""
    from reportlab.graphics.barcode import qr

    widget = qr.QrCodeWidget(str(target_url))
    widget.qr.make()
    mod_count = widget.qr.getModuleCount()
    quiet = 2
    grid_size = mod_count + (quiet * 2)
    raw = Image.new('RGB', (grid_size, grid_size), (255, 255, 255))
    pixels = raw.load()
    for r in range(mod_count):
        for c in range(mod_count):
            if widget.qr.isDark(r, c):
                pixels[c + quiet, r + quiet] = (15, 23, 42)
    return raw.resize((box_size_px, box_size_px), Image.Resampling.NEAREST)


def _get_site_origin(base_url=None):
    return (base_url or getattr(settings, 'SITE_BASE_URL', '') or 'https://libraryrank.ums.ac.id:8002').rstrip('/')


def build_certificate_verify_url(cert_number, base_url=None):
    """Build verification URL for certificate QR codes."""
    from urllib.parse import quote

    origin = _get_site_origin(base_url)
    if not cert_number:
        return f"{origin}/sertifikat/cek/"
    return f"{origin}/sertifikat/cek/?nomor={quote(str(cert_number), safe='')}"


MAX_EMAIL_MATERIAL_ATTACHMENT_BYTES = 5 * 1024 * 1024


def build_seminar_material_token(seminar_id):
    """Generate an HMAC-signed token authorizing material download from email links."""
    from django.core.signing import Signer

    return Signer(salt='seminar-material').sign(str(int(seminar_id)))


def verify_seminar_material_token(seminar_id, token):
    """Verify an HMAC-signed email material download token for the given seminar."""
    from django.core.signing import BadSignature, Signer

    if not token:
        return False
    try:
        unsigned = Signer(salt='seminar-material').unsign(str(token))
        return int(unsigned) == int(seminar_id)
    except (BadSignature, TypeError, ValueError):
        return False


def build_seminar_material_download_url(seminar_id, base_url=None, include_token=True):
    """Build protected material download URL, optionally signed for email recipients."""
    from urllib.parse import quote

    origin = _get_site_origin(base_url)
    url = f"{origin}/seminar/{int(seminar_id)}/materi/"
    if include_token:
        token = build_seminar_material_token(seminar_id)
        return f"{url}?token={quote(token, safe='')}"
    return url


def render_certificate_pdf_bytes(seminar, member_name, member_id, cert_number=None, verify_url=None):
    """Render certificate PDF bytes for a seminar template without persisting to a model."""
    if not seminar.cert_template:
        logger.info(f"Seminar {seminar.id} does not have a cert_template configured.")
        return None

    try:
        with Image.open(seminar.cert_template.path) as template_img:
            img = template_img.convert('RGB')
    except Exception as e:
        logger.error(f"Error opening cert template for seminar {seminar.id}: {e}")
        return None

    img_w, img_h = img.size
    draw = ImageDraw.Draw(img)
    member_name = str(member_name or '').strip()

    show_number = getattr(seminar, 'cert_show_number', True)
    if show_number and cert_number:
        num_font = _get_font('arial.ttf', size=max(18, int(seminar.cert_name_font_size * 0.45)))
        num_y = seminar.cert_number_pos_y
        num_color = (71, 85, 105)
        bbox = draw.textbbox((0, 0), cert_number, font=num_font)
        text_w = bbox[2] - bbox[0]
        num_x = _calc_centered_x(img_w, text_w, getattr(seminar, 'cert_number_pos_x', 50))
        draw.text((num_x, num_y), cert_number, font=num_font, fill=num_color)

    name_font = _get_font(seminar.cert_font_family, size=seminar.cert_name_font_size)
    name_color = _hex_to_rgb(seminar.cert_name_color, default=(30, 41, 59))
    name_y = seminar.cert_name_pos_y
    bbox_name = draw.textbbox((0, 0), member_name, font=name_font)
    name_w = bbox_name[2] - bbox_name[0]
    name_x = _calc_centered_x(img_w, name_w, getattr(seminar, 'cert_name_pos_x', 50))
    draw.text((name_x, name_y), member_name, font=name_font, fill=name_color)

    if seminar.cert_show_nim and member_id:
        nim_text = f"NIM / NIDN: {member_id}"
        nim_font = _get_font('arial.ttf', size=max(20, int(seminar.cert_name_font_size * 0.42)))
        nim_color = (100, 116, 139)
        nim_y = seminar.cert_nim_pos_y
        bbox_nim = draw.textbbox((0, 0), nim_text, font=nim_font)
        nim_w = bbox_nim[2] - bbox_nim[0]
        nim_x = _calc_centered_x(img_w, nim_w, getattr(seminar, 'cert_nim_pos_x', 50))
        draw.text((nim_x, nim_y), nim_text, font=nim_font, fill=nim_color)

    if getattr(seminar, 'cert_show_qr', False):
        qr_target = verify_url or build_certificate_verify_url(cert_number or member_id)
        try:
            qr_size = max(110, min(220, int(min(img_w, img_h) * 0.14)))
            qr_img = _render_qr_pil_image(qr_target, qr_size)
            qr_x = _calc_centered_x(img_w, qr_size, getattr(seminar, 'cert_qr_pos_x', 85))
            qr_y = min(max(0, img_h - qr_size), int(getattr(seminar, 'cert_qr_pos_y', 780) or 0))
            img.paste(qr_img, (qr_x, qr_y))
        except Exception as qr_err:
            logger.warning("Failed rendering certificate QR for seminar %s: %s", seminar.id, qr_err)

    pdf_io = io.BytesIO()
    img.save(pdf_io, format='PDF', resolution=300.0)
    return pdf_io.getvalue()


def generate_certificate_pdf(registration, member_name=None):
    """
    Generates a high-resolution PDF certificate for the given SeminarRegistration.
    Saves the PDF to registration.certificate_pdf and returns the PDF bytes.
    """
    seminar = registration.seminar
    if not seminar.cert_template:
        logger.info(f"Seminar {seminar.id} does not have a cert_template configured.")
        return None

    if not member_name:
        member_name, _ = _resolve_participant_contact(registration)
    else:
        member_name = str(member_name).strip()

    show_number = getattr(seminar, 'cert_show_number', True)
    cert_number = (registration.certificate_number or '').strip() or None
    if not cert_number and seminar.cert_number_template:
        try:
            existing_numbers = set(
                seminar.registrations.exclude(pk=registration.pk)
                .exclude(certificate_number__isnull=True)
                .exclude(certificate_number='')
                .values_list('certificate_number', flat=True)
            )
            seq = len(existing_numbers) + 1
            local_sem_dt = timezone.localtime(seminar.date) if seminar.date and timezone.is_aware(seminar.date) else seminar.date
            while True:
                fmt_kwargs = {
                    'num': seq,
                    'year': local_sem_dt.strftime('%Y') if local_sem_dt else '',
                    'month': local_sem_dt.strftime('%m') if local_sem_dt else '',
                    'day': local_sem_dt.strftime('%d') if local_sem_dt else '',
                    'nim': registration.member_id,
                }
                candidate = seminar.cert_number_template.format(**fmt_kwargs)
                if candidate not in existing_numbers:
                    cert_number = candidate
                    break
                next_candidate = seminar.cert_number_template.format(**{**fmt_kwargs, 'num': seq + 1})
                if next_candidate == candidate:
                    cert_number = candidate
                    break
                seq += 1
        except Exception:
            cert_number = seminar.cert_number_template

        registration.certificate_number = cert_number

    pdf_bytes = render_certificate_pdf_bytes(
        seminar,
        member_name=member_name,
        member_id=registration.member_id,
        cert_number=cert_number,
        verify_url=build_certificate_verify_url(cert_number or registration.member_id),
    )
    if pdf_bytes is None:
        return None

    filename = f"Sertifikat_{registration.member_id}_{registration.seminar_id}.pdf"
    old_pdf = registration.certificate_pdf.name if registration.certificate_pdf else ''
    if old_pdf:
        from leaderboard.models import SeminarRegistration, _delete_field_file_if_unused
        _delete_field_file_if_unused(SeminarRegistration, 'certificate_pdf', old_pdf, exclude_pk=registration.pk)
    registration.certificate_pdf.save(filename, ContentFile(pdf_bytes), save=True)
    return pdf_bytes


def _get_seminar_material_payload(seminar):
    """Return (has_material_file, material_file, material_url, email_text_block) for a Seminar."""
    material_file = getattr(seminar, 'material_file', None)
    has_material_file = bool(
        material_file
        and getattr(material_file, 'name', None)
        and material_file.storage.exists(material_file.name)
    )
    material_link = (getattr(seminar, 'material_url', None) or '').strip()
    if not (has_material_file or material_link):
        return False, None, '', ''

    parts = ["\nMateri Presentasi:"]
    if has_material_file:
        parts.append(f"- Unduh File Materi: {build_seminar_material_download_url(seminar.pk)}")
    if material_link:
        parts.append(f"- Link Materi Eksternal: {material_link}")
    return has_material_file, material_file, material_link, "\n".join(parts) + "\n"


def _attach_seminar_material_to_email(email_msg, seminar, has_material_file, material_file, cached_bytes=None):
    """Attach material file to EmailMessage if within MAX_EMAIL_MATERIAL_ATTACHMENT_BYTES."""
    if not has_material_file or not material_file:
        return
    try:
        if cached_bytes is not None:
            mat_bytes = cached_bytes
        else:
            if material_file.size > MAX_EMAIL_MATERIAL_ATTACHMENT_BYTES:
                return
            with material_file.open('rb') as mat_fh:
                mat_bytes = mat_fh.read()
        if len(mat_bytes) > MAX_EMAIL_MATERIAL_ATTACHMENT_BYTES:
            return
        import mimetypes

        mat_name = os.path.basename(material_file.name)
        mime_type, _ = mimetypes.guess_type(mat_name)
        email_msg.attach(mat_name, mat_bytes, mime_type or 'application/octet-stream')
    except Exception as mat_err:
        logger.warning("Failed attaching material for seminar %s: %s", seminar.id, mat_err)


def send_certificate_email(registration, member_name=None, target_email=None, connection=None):
    """
    Dispatches the email with the generated PDF e-certificate attached
    using primary email resolved from Koha (or non-dummy fallback).
    """
    seminar = registration.seminar
    if not member_name or not target_email:
        resolved_name, resolved_email = _resolve_participant_contact(registration, member_name=member_name)
        resolved_name = member_name or resolved_name
        target_email = target_email or resolved_email
    else:
        resolved_name = str(member_name).strip()

    if not target_email:
        logger.warning(f"Cannot send certificate email: No valid Koha/primary email for {registration.member_id}")
        return False

    # Ensure certificate PDF is generated
    if not registration.certificate_pdf:
        generate_certificate_pdf(registration, member_name=resolved_name)

    if not registration.certificate_pdf:
        logger.warning(f"Cannot send email: Failed to generate certificate for {registration.id}")
        return False

    local_sem_date = timezone.localtime(seminar.date) if seminar.date and timezone.is_aware(seminar.date) else seminar.date
    cert_no = (getattr(registration, 'certificate_number', None) or '').strip()
    cert_detail_lines = ""
    if cert_no:
        verify_link = build_certificate_verify_url(cert_no)
        cert_detail_lines = (
            f"- Nomor Sertifikat: {cert_no}\n"
            f"- Cek Keaslian: {verify_link}\n"
        )
    has_material_file, material_file, _, material_lines = _get_seminar_material_payload(seminar)

    subject = f"Sertifikat Kegiatan: {seminar.title}"
    body = (
        f"Halo {resolved_name},\n\n"
        f"Terima kasih telah mengikuti kegiatan {seminar.title}.\n"
        f"Berikut kami kirimkan e-sertifikat keikutsertaan Anda.\n\n"
        f"Detail Kegiatan:\n"
        f"- Narasumber: {seminar.speaker}\n"
        f"- Tanggal: {local_sem_date.strftime('%d %B %Y')}\n"
        f"{cert_detail_lines}"
        f"- Status: Kehadiran Terverifikasi (+{seminar.points_attend} XP)\n"
        f"{material_lines}\n"
        f"Salam Hangat,\n"
        f"Perpustakaan Universitas Muhammadiyah Surakarta"
    )

    try:
        from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', 'library@ums.ac.id')
        email = EmailMessage(
            subject=subject,
            body=body,
            from_email=from_email,
            to=[target_email],
            connection=connection,
        )

        # Attach PDF
        registration.certificate_pdf.seek(0)
        pdf_content = registration.certificate_pdf.read()
        filename = f"Sertifikat_{registration.member_id}.pdf"
        email.attach(filename, pdf_content, 'application/pdf')

        _attach_seminar_material_to_email(email, seminar, has_material_file, material_file)

        email.send(fail_silently=False)
        registration.certificate_sent_at = timezone.now()
        update_fields = ['certificate_sent_at']
        if registration.email != target_email:
            registration.email = target_email
            update_fields.append('email')
        registration.save(update_fields=update_fields)
        logger.info(f"Certificate email successfully sent to {target_email} for seminar {seminar.id}")
        return True
    except Exception as e:
        logger.error(f"Error sending certificate email to {target_email}: {e}")
        return False


def send_seminar_certificates_batch(
    seminar,
    registrations_queryset=None,
    only_unsent=True,
    progress_callback=None,
    should_cancel=None,
):
    """Send PDF certificates to attended participants, matched by NIM against Koha/manual email."""
    if not seminar.cert_template:
        return {
            'no_template': True,
            'sent': 0,
            'already_sent': 0,
            'skipped_no_email': [],
            'failed': [],
            'cancelled': False,
            'total': 0,
        }

    qs = registrations_queryset if registrations_queryset is not None else seminar.registrations.all()
    attended_qs = qs.filter(status='attended')
    already_sent = attended_qs.filter(certificate_sent_at__isnull=False).count() if only_unsent else 0
    target_qs = attended_qs.filter(certificate_sent_at__isnull=True) if only_unsent else attended_qs
    targets = list(target_qs)
    total = len(targets)

    sent = 0
    skipped_no_email = []
    failed = []
    cancelled = False

    if progress_callback:
        progress_callback(processed=0, total=total, current_nim='', sent=0, skipped_no_email=[], failed=[])

    mail_conn = None
    try:
        if targets:
            try:
                mail_conn = get_connection(fail_silently=False)
                mail_conn.open()
            except Exception:
                mail_conn = None

        for idx, reg in enumerate(targets, 1):
            if should_cancel and should_cancel():
                cancelled = True
                break

            resolved_name, target_email = _resolve_participant_contact(reg)
            if not target_email:
                skipped_no_email.append(reg.member_id)
            elif send_certificate_email(reg, member_name=resolved_name, target_email=target_email, connection=mail_conn):
                sent += 1
            else:
                failed.append(reg.member_id)

            if progress_callback:
                progress_callback(
                    processed=idx,
                    total=total,
                    current_nim=reg.member_id,
                    sent=sent,
                    skipped_no_email=skipped_no_email,
                    failed=failed,
                )
    finally:
        if mail_conn is not None:
            try:
                mail_conn.close()
            except Exception:
                pass

    return {
        'no_template': False,
        'sent': sent,
        'already_sent': already_sent,
        'skipped_no_email': skipped_no_email,
        'failed': failed,
        'cancelled': cancelled,
        'total': total,
    }


def build_seminar_ics_payload(seminar, portal_url=None):
    """Build an RFC 5545 iCalendar (.ics) string for a Seminar instance."""
    from datetime import timedelta, timezone as dt_timezone

    def _ics_escape(val):
        return (
            str(val or '')
            .replace('\\', '\\\\')
            .replace(';', '\\;')
            .replace(',', '\\,')
            .replace('\r\n', '\\n')
            .replace('\n', '\\n')
        )

    dt_start = seminar.date.astimezone(dt_timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    dt_end = (seminar.date + timedelta(hours=2)).astimezone(dt_timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    dt_stamp = timezone.now().astimezone(dt_timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    loc = seminar.location or 'Ruang Seminar Perpustakaan UMS'
    desc_parts = [f"Narasumber: {seminar.speaker}"]
    if seminar.description:
        desc_parts.append(seminar.description.strip())
    if portal_url:
        desc_parts.append(f"Portal Seminar: {portal_url}")
    description = '\n\n'.join(desc_parts)

    lines = [
        'BEGIN:VCALENDAR',
        'VERSION:2.0',
        'PRODID:-//UMSLibrary//LibraryRank Seminar//ID',
        'CALSCALE:GREGORIAN',
        'BEGIN:VEVENT',
        f'UID:seminar-{seminar.id}@libraryrank.ums.ac.id',
        f'DTSTAMP:{dt_stamp}',
        f'DTSTART:{dt_start}',
        f'DTEND:{dt_end}',
        f'SUMMARY:{_ics_escape(seminar.title)}',
        f'LOCATION:{_ics_escape(loc)}',
        f'DESCRIPTION:{_ics_escape(description)}',
        'END:VEVENT',
        'END:VCALENDAR',
    ]
    return '\r\n'.join(lines) + '\r\n'


def send_seminar_broadcast_batch(
    seminar,
    registrations_queryset,
    subject,
    message_body,
    attach_ics=False,
    attach_material=False,
    portal_url=None,
    progress_callback=None,
    should_cancel=None,
):
    """Send reminder/broadcast emails to selected seminar registrations with progress & cancel support."""
    targets = list(registrations_queryset)
    total = len(targets)
    sent = 0
    skipped_no_email = []
    failed = []
    cancelled = False

    if progress_callback:
        progress_callback(processed=0, total=total, current_nim='', sent=0, skipped_no_email=[], failed=[])

    ics_payload = build_seminar_ics_payload(seminar, portal_url=portal_url) if attach_ics else None
    has_material_file, material_file, _, material_lines = (
        _get_seminar_material_payload(seminar) if attach_material else (False, None, '', '')
    )
    cached_material_bytes = None
    if attach_material and has_material_file:
        try:
            if material_file.size <= MAX_EMAIL_MATERIAL_ATTACHMENT_BYTES:
                with material_file.open('rb') as mat_fh:
                    cached_material_bytes = mat_fh.read()
        except Exception as mat_err:
            logger.warning("Failed preloading material for seminar %s: %s", seminar.id, mat_err)

    from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@ums.ac.id') or 'noreply@ums.ac.id'

    mail_conn = None
    try:
        if targets:
            try:
                mail_conn = get_connection(fail_silently=False)
                mail_conn.open()
            except Exception:
                mail_conn = None

        for idx, reg in enumerate(targets, 1):
            if should_cancel and should_cancel():
                cancelled = True
                break

            resolved_name, target_email = _resolve_participant_contact(reg)
            if not target_email:
                skipped_no_email.append(reg.member_id)
            else:
                try:
                    personalized = (
                        f"Halo {resolved_name or reg.member_id},\n\n"
                        f"{message_body.strip()}\n"
                        f"{material_lines}"
                    )
                    msg = EmailMessage(
                        subject=subject,
                        body=personalized,
                        from_email=from_email,
                        to=[target_email],
                        connection=mail_conn,
                    )
                    if ics_payload:
                        msg.attach(f"seminar-{seminar.id}.ics", ics_payload.encode('utf-8'), 'text/calendar; method=PUBLISH')
                    if attach_material:
                        _attach_seminar_material_to_email(
                            msg, seminar, has_material_file, material_file, cached_bytes=cached_material_bytes
                        )
                    msg.send(fail_silently=False)
                    sent += 1
                except Exception as exc:
                    logger.error("Broadcast email failed for %s (%s): %s", reg.member_id, target_email, exc)
                    failed.append(reg.member_id)

            if progress_callback:
                progress_callback(
                    processed=idx,
                    total=total,
                    current_nim=reg.member_id,
                    sent=sent,
                    skipped_no_email=skipped_no_email,
                    failed=failed,
                )
    finally:
        if mail_conn is not None:
            try:
                mail_conn.close()
            except Exception:
                pass

    return {
        'total': total,
        'sent': sent,
        'skipped_no_email': skipped_no_email,
        'failed': failed,
        'cancelled': cancelled,
    }
