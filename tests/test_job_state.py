import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from job_state import update_job, write_json


class JobStateTests(unittest.TestCase):
    def test_failed_serialization_preserves_previous_snapshot(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "clips.json"
            write_json(path, ["complete"])
            with self.assertRaises(TypeError):
                write_json(path, ["partial", object()])
            self.assertEqual(json.loads(path.read_text()), ["complete"])
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_concurrent_job_updates_retain_each_field(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "job.json"
            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(lambda i: update_job(path, {str(i): i}), range(24)))
            self.assertEqual(json.loads(path.read_text()), {str(i): i for i in range(24)})
