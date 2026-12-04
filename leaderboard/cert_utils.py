import os
import io
import logging
from PIL import Image, ImageDraw, ImageFont
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.mail import EmailMessage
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


def generate_certificate_pdf(registration, member_name=None):
    """
    Generates a high-resolution PDF certificate for the given SeminarRegistration.
    Saves the PDF to registration.certificate_pdf and returns the ContentFile / bytes.
    """
    seminar = registration.seminar
    if not seminar.cert_template:
        logger.info(f"Seminar {seminar.id} does not have a cert_template configured.")
        return None

    if not member_name:
        member_name, _ = _resolve_participant_contact(registration)
    else:
        member_name = str(member_name).strip()

    # Open template image
    try:
        template_img = Image.open(seminar.cert_template.path)
        img = template_img.convert('RGB')
    except Exception as e:
        logger.error(f"Error opening cert template for seminar {seminar.id}: {e}")
        return None

    img_w, img_h = img.size
    draw = ImageDraw.Draw(img)

    # 1. Draw Certificate Number (if enabled and configured)
    show_number = getattr(seminar, 'cert_show_number', True)
    cert_number = registration.certificate_number
    if show_number and not cert_number and seminar.cert_number_template:
        try:
            existing_numbers = set(
                seminar.registrations.exclude(pk=registration.pk)
                .exclude(certificate_number__isnull=True)
                .exclude(certificate_number='')
                .values_list('certificate_number', flat=True)
            )
            seq = len(existing_numbers) + 1
            while True:
                fmt_kwargs = {
                    'num': seq,
                    'year': seminar.date.strftime('%Y'),
                    'month': seminar.date.strftime('%m'),
                    'day': seminar.date.strftime('%d'),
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

    if show_number and cert_number:
        num_font = _get_font('arial.ttf', size=max(18, int(seminar.cert_name_font_size * 0.45)))
        num_y = seminar.cert_number_pos_y
        num_color = (71, 85, 105) # Slate gray
        
        bbox = draw.textbbox((0, 0), cert_number, font=num_font)
        text_w = bbox[2] - bbox[0]
        num_x = _calc_centered_x(img_w, text_w, getattr(seminar, 'cert_number_pos_x', 50))
        draw.text((num_x, num_y), cert_number, font=num_font, fill=num_color)

    # 2. Draw Participant Name
    name_font = _get_font(seminar.cert_font_family, size=seminar.cert_name_font_size)
    name_color = _hex_to_rgb(seminar.cert_name_color, default=(30, 41, 59))
    name_y = seminar.cert_name_pos_y

    bbox_name = draw.textbbox((0, 0), member_name, font=name_font)
    name_w = bbox_name[2] - bbox_name[0]
    name_x = _calc_centered_x(img_w, name_w, getattr(seminar, 'cert_name_pos_x', 50))
    draw.text((name_x, name_y), member_name, font=name_font, fill=name_color)

    # 3. Draw NIM (if enabled)
    if seminar.cert_show_nim and registration.member_id:
        nim_text = f"NIM / NIDN: {registration.member_id}"
        nim_font = _get_font('arial.ttf', size=max(20, int(seminar.cert_name_font_size * 0.42)))
        nim_color = (100, 116, 139) # #64748b
        nim_y = seminar.cert_nim_pos_y

        bbox_nim = draw.textbbox((0, 0), nim_text, font=nim_font)
        nim_w = bbox_nim[2] - bbox_nim[0]
        nim_x = _calc_centered_x(img_w, nim_w, getattr(seminar, 'cert_nim_pos_x', 50))
        draw.text((nim_x, nim_y), nim_text, font=nim_font, fill=nim_color)

    # 4. Convert Canvas to PDF
    pdf_io = io.BytesIO()
    img.save(pdf_io, format='PDF', resolution=300.0)
    pdf_bytes = pdf_io.getvalue()

    # Save to model
    safe_title = "".join(c for c in seminar.title if c.isalnum() or c in (' ', '_', '-')).strip()[:30]
    filename = f"Sertifikat_{registration.member_id}_{registration.seminar_id}.pdf"
    
    registration.certificate_pdf.save(filename, ContentFile(pdf_bytes), save=True)
    return pdf_bytes


def send_certificate_email(registration, member_name=None, target_email=None):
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

    subject = f"Sertifikat Kegiatan: {seminar.title}"
    body = (
        f"Halo {resolved_name},\n\n"
        f"Terima kasih telah mengikuti kegiatan {seminar.title}.\n"
        f"Berikut kami kirimkan e-sertifikat keikutsertaan Anda.\n\n"
        f"Detail Kegiatan:\n"
        f"- Narasumber: {seminar.speaker}\n"
        f"- Tanggal: {seminar.date.strftime('%d %B %Y')}\n"
        f"- Status: Kehadiran Terverifikasi (+{seminar.points_attend} XP)\n\n"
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
        )

        # Attach PDF
        registration.certificate_pdf.seek(0)
        pdf_content = registration.certificate_pdf.read()
        filename = f"Sertifikat_{registration.member_id}.pdf"
        email.attach(filename, pdf_content, 'application/pdf')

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


def send_seminar_certificates_batch(seminar, registrations_queryset=None, only_unsent=True):
    """Send PDF certificates to attended participants, matched by NIM against Koha primary email."""
    if not seminar.cert_template:
        return {
            'no_template': True,
            'sent': 0,
            'already_sent': 0,
            'skipped_no_email': [],
            'failed': [],
        }

    qs = registrations_queryset if registrations_queryset is not None else seminar.registrations.all()
    attended_qs = qs.filter(status='attended')
    already_sent = attended_qs.filter(certificate_sent_at__isnull=False).count() if only_unsent else 0
    target_qs = attended_qs.filter(certificate_sent_at__isnull=True) if only_unsent else attended_qs

    sent = 0
    skipped_no_email = []
    failed = []

    for reg in target_qs:
        resolved_name, target_email = _resolve_participant_contact(reg)
        if not target_email:
            skipped_no_email.append(reg.member_id)
            continue
        if send_certificate_email(reg, member_name=resolved_name, target_email=target_email):
            sent += 1
        else:
            failed.append(reg.member_id)

    return {
        'no_template': False,
        'sent': sent,
        'already_sent': already_sent,
        'skipped_no_email': skipped_no_email,
        'failed': failed,
    }
