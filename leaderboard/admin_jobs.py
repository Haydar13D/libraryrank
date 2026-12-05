import logging
import threading
import uuid

from django.core.cache import caches
from django.db import connections, transaction

logger = logging.getLogger(__name__)
JOB_TTL_SECONDS = 3600


def _job_cache():
    try:
        return caches['admin_jobs']
    except Exception:
        return caches['default']


def _job_key(job_id):
    return f"admin_job_{job_id}"


def _cancel_key(job_id):
    return f"admin_job_cancel_{job_id}"


def create_job(title, total=0, owner_id=None, redirect_url=''):
    """Create a tracked background Admin job and return its job_id."""
    job_id = uuid.uuid4().hex[:16]
    payload = {
        'job_id': job_id,
        'owner_id': owner_id,
        'title': str(title or 'Memproses Tugas'),
        'status': 'running',
        'total': int(total or 0),
        'processed': 0,
        'succeeded': 0,
        'skipped': 0,
        'failed': 0,
        'current_item': '',
        'skipped_items': [],
        'failed_items': [],
        'message': '',
        'redirect_url': redirect_url or '',
    }
    store = _job_cache()
    store.delete(_cancel_key(job_id))
    store.set(_job_key(job_id), payload, JOB_TTL_SECONDS)
    return job_id


def get_job(job_id):
    return _job_cache().get(_job_key(job_id))


def update_job(job_id, **fields):
    store = _job_cache()
    payload = store.get(_job_key(job_id))
    if not isinstance(payload, dict):
        return None
    for k, v in fields.items():
        if k in ('skipped_items', 'failed_items') and isinstance(v, list):
            payload[k] = list(v)[:50]
        else:
            payload[k] = v
    store.set(_job_key(job_id), payload, JOB_TTL_SECONDS)
    return payload


def cancel_job(job_id):
    store = _job_cache()
    store.set(_cancel_key(job_id), True, JOB_TTL_SECONDS)
    return update_job(job_id, message='Permintaan penghentian diterima...')


def is_job_cancelled(job_id):
    return bool(_job_cache().get(_cancel_key(job_id)))


def launch_job_thread(job_id, target_fn):
    """Run target_fn on a daemon thread after the current DB transaction commits."""
    def _runner():
        try:
            target_fn()
        except Exception as exc:
            logger.exception("Admin background job %s failed", job_id)
            update_job(job_id, status='error', message=f"Terjadi kesalahan: {exc}")
        finally:
            connections.close_all()

    def _start():
        thread = threading.Thread(target=_runner, name=f"admin-job-{job_id}", daemon=True)
        thread.start()
        return thread

    if transaction.get_connection().in_atomic_block:
        transaction.on_commit(_start)
        return None
    return _start()
