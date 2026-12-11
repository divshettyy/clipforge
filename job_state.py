"""Publish complete JSON snapshots and serialize in-process job-field updates."""
import json
import os
import tempfile
import threading

_job_lock = threading.Lock()


def write_json(path, data):
    fd, staged = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=1)
        os.replace(staged, path)
    finally:
        if os.path.exists(staged):
            os.unlink(staged)


def update_job(path, fields, initial=None):
    with _job_lock:
        try:
            with open(path, encoding="utf-8") as stream:
                job = json.load(stream)
        except FileNotFoundError:
            job = dict(initial or {})
        job.update(fields)
        write_json(path, job)
