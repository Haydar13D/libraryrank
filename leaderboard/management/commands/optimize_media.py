import os
from django.conf import settings
from django.core.management.base import BaseCommand
from django.core.files.storage import default_storage
from leaderboard.models import (
    Reward,
    Seminar,
    SeminarRegistration,
    SeminarUpload,
    _compress_uploaded_image,
    _delete_field_file_if_unused,
)


class Command(BaseCommand):
    help = "Compress existing Seminar/Reward media images to WebP and optionally prune unreferenced files."

    def add_arguments(self, parser):
        parser.add_argument(
            '--prune-orphans',
            action='store_true',
            help='Delete files in media subfolders that are no longer referenced by any database row.',
        )

    def _optimize_field(self, instance, model_cls, field_name, max_width, max_height, quality):
        field = getattr(instance, field_name, None)
        if not field or not field.name:
            return 0, 0, False
        if not default_storage.exists(field.name):
            return 0, 0, False

        old_name = field.name
        try:
            old_size = default_storage.size(old_name)
        except Exception:
            old_size = 0

        if old_name.lower().endswith('.webp'):
            # Re-verify dimensions only if larger than target width
            from PIL import Image
            try:
                with default_storage.open(old_name, 'rb') as fh:
                    with Image.open(fh) as im:
                        if im.width <= max_width and (max_height is None or im.height <= max_height):
                            return 0, 0, False
            except Exception:
                return 0, 0, False

        with default_storage.open(old_name, 'rb') as fh:
            compressed, orig_dims, new_dims = _compress_uploaded_image(
                fh, max_width=max_width, max_height=max_height, quality=quality
            )

        # Preserve original base filename without existing extension
        base_name = os.path.splitext(os.path.basename(old_name))[0] or 'media'
        compressed.name = f'{base_name}.webp'
        field.save(compressed.name, compressed, save=False)

        update_fields = [field_name]
        if field_name == 'cert_template' and orig_dims and new_dims and orig_dims[1] > 0 and orig_dims[1] != new_dims[1]:
            scale = new_dims[1] / float(orig_dims[1])
            for y_attr in ('cert_name_pos_y', 'cert_nim_pos_y', 'cert_number_pos_y', 'cert_qr_pos_y'):
                old_y = getattr(instance, y_attr, None)
                if old_y is not None:
                    setattr(instance, y_attr, max(0, min(new_dims[1], int(round(old_y * scale)))))
                    update_fields.append(y_attr)

        model_cls.objects.filter(pk=instance.pk).update(**{f: getattr(instance, f) for f in update_fields})

        try:
            new_size = default_storage.size(field.name)
        except Exception:
            new_size = 0

        if old_name != field.name:
            _delete_field_file_if_unused(model_cls, field_name, old_name, exclude_pk=instance.pk)

        return old_size, new_size, True

    def handle(self, *args, **options):
        total_before = 0
        total_after = 0
        converted = 0

        for r in Reward.objects.exclude(image='').exclude(image__isnull=True):
            b, a, changed = self._optimize_field(r, Reward, 'image', max_width=500, max_height=500, quality=85)
            if changed:
                converted += 1
                total_before += b
                total_after += a
                self.stdout.write(f"[Reward #{r.pk}] {b/1024:.1f} KB -> {a/1024:.1f} KB ({r.image.name})")

        for s in Seminar.objects.all():
            if s.image:
                b, a, changed = self._optimize_field(s, Seminar, 'image', max_width=1280, max_height=None, quality=84)
                if changed:
                    converted += 1
                    total_before += b
                    total_after += a
                    self.stdout.write(f"[Seminar #{s.pk} poster] {b/1024:.1f} KB -> {a/1024:.1f} KB ({s.image.name})")
            if s.cert_template:
                b, a, changed = self._optimize_field(s, Seminar, 'cert_template', max_width=2480, max_height=None, quality=90)
                if changed:
                    converted += 1
                    total_before += b
                    total_after += a
                    self.stdout.write(f"[Seminar #{s.pk} template] {b/1024:.1f} KB -> {a/1024:.1f} KB ({s.cert_template.name})")

        saved_mb = (total_before - total_after) / (1024 * 1024)
        self.stdout.write(
            self.style.SUCCESS(
                f"Done: {converted} images optimized ({total_before/1024/1024:.2f} MB -> {total_after/1024/1024:.2f} MB, saved {saved_mb:.2f} MB)."
            )
        )

        # Audit or prune orphan files across media/seminars, cert_templates, rewards, certificates
        referenced = set()
        for name in Reward.objects.values_list('image', flat=True):
            if name:
                referenced.add(name.replace('\\', '/'))
        for img, tpl, mat in Seminar.objects.values_list('image', 'cert_template', 'material_file'):
            if img:
                referenced.add(img.replace('\\', '/'))
            if tpl:
                referenced.add(tpl.replace('\\', '/'))
            if mat:
                referenced.add(mat.replace('\\', '/'))
        for pdf in SeminarRegistration.objects.values_list('certificate_pdf', flat=True):
            if pdf:
                referenced.add(pdf.replace('\\', '/'))
        for csvf in SeminarUpload.objects.values_list('csv_file', flat=True):
            if csvf:
                referenced.add(csvf.replace('\\', '/'))

        media_root = str(settings.MEDIA_ROOT)
        orphans = []
        for sub in ('seminars', 'cert_templates', 'rewards', 'certificates', 'seminar_materials'):
            subdir = os.path.join(media_root, sub)
            if not os.path.isdir(subdir):
                continue
            for fn in os.listdir(subdir):
                full_p = os.path.join(subdir, fn)
                if not os.path.isfile(full_p):
                    continue
                rel = f"{sub}/{fn}"
                if rel not in referenced:
                    orphans.append((rel, os.path.getsize(full_p)))

        if orphans:
            orphan_mb = sum(sz for _, sz in orphans) / (1024 * 1024)
            if options['prune_orphans']:
                for rel, _ in orphans:
                    default_storage.delete(rel)
                self.stdout.write(self.style.WARNING(f"Pruned {len(orphans)} orphan files ({orphan_mb:.2f} MB)."))
            else:
                self.stdout.write(f"Found {len(orphans)} orphan files ({orphan_mb:.2f} MB). Run with --prune-orphans to remove them.")
