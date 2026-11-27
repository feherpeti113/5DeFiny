import tempfile
import unittest
import zipfile
import json
from pathlib import Path

from export_source import EXPORT_LOG_NAME, create_archive


class SourceExportTests(unittest.TestCase):
    def test_export_zip_contains_portable_log_with_file_decisions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'main.py').write_text('print("ok")\n', encoding='utf-8')
            (root / 'VERSION').write_text('2.0.11\n', encoding='utf-8')
            (root / 'credentials.ini').write_text(
                'password = should-not-be-copied\n', encoding='utf-8')
            (root / 'slicer_runtime.log').write_text(
                json.dumps({'event': 'session_started',
                            'started_utc': '2026-11-18T10:00:00+00:00'})
                + '\n' + json.dumps({
                    'event': 'session_finished',
                    'started_utc': '2026-11-18T10:00:00+00:00',
                    'timestamp_utc': '2026-11-18T10:05:12+00:00',
                    'duration_seconds': 312.0,
                    'reason': 'application_exit',
                }) + '\n', encoding='utf-8')
            output = root / 'review.zip'

            count = create_archive(root, output, max_size=100_000)

            self.assertEqual(count, 4)
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(
                    set(archive.namelist()),
                    {'main.py', 'VERSION', 'slicer_runtime.log', EXPORT_LOG_NAME})
                log = archive.read(EXPORT_LOG_NAME).decode('utf-8')
            self.assertIn('source_files_included=3', log)
            self.assertIn('- main.py', log)
            self.assertIn('- credentials.ini: sensitive filename', log)
            self.assertIn('started_utc=2026-11-18T10:00:00+00:00', log)
            self.assertIn('total_runtime_seconds=312.0', log)
            self.assertNotIn(str(root), log)

    def test_numbered_runtime_log_is_exported_and_summarized(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'slicer_runtime_0007.log').write_text(
                json.dumps({
                    'event': 'session_finished',
                    'started_utc': '2026-11-18T11:00:00+00:00',
                    'timestamp_utc': '2026-11-18T11:02:00+00:00',
                    'duration_seconds': 120.0,
                    'reason': 'application_exit',
                }) + '\n', encoding='utf-8')
            output = root / 'numbered.zip'

            create_archive(root, output, max_size=100_000)

            with zipfile.ZipFile(output) as archive:
                names = set(archive.namelist())
                log = archive.read(EXPORT_LOG_NAME).decode('utf-8')
            self.assertIn('slicer_runtime_0007.log', names)
            self.assertIn('total_runtime_seconds=120.0', log)

    def test_full_export_keeps_project_assets_and_all_session_logs(self):
        files = {
            'VERSION': b'2.0.11\n',
            'fiveaxis_headless.py': b'print("headless")\n',
            'headless_results/analysis.csv': b'x,y,z\n1,2,3\n',
            'diagnostics/measurements.csv': b'z\n1\n',
            'workspace_map/points.obj': b'v 1 2 3\n',
            'modell.stl': b'\0' * 84,
            'versions/v2.0.10/MECHANICAL_RECHECK.zip': b'release material',
            'logs/headless.log': b'analysis output\n',
            'logs/slicer_runtime.log': b'{"event": "session_started"}\n',
            'logs/slicer_runtime_10000.log': b' ' * 1_000_001 + (
                b'{"event":"session_finished","duration_seconds":60}\n'),
            'logs/slicer_runtime_9999.log': b'{"event":"session_finished"}\n',
        }
        excluded = (
            '.git/config', '.venv/bin/python', '.claude/scheduled_tasks.lock',
            '__pycache__/main.pyc', 'credentials.ini',
            'FiveAxis_v2.0.10_Source.zip', 'export.log', '.FiveAxis_export_other.tmp',
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, data in files.items():
                file = root / name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(data)
            for name in excluded:
                file = root / name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text('excluded', encoding='utf-8')
            output = root / 'complete.zip'
            output.write_bytes(b'old export')

            create_archive(root, output, full=True)

            with zipfile.ZipFile(output) as archive:
                self.assertEqual(
                    set(archive.namelist()), {*files, EXPORT_LOG_NAME})
                for name, data in files.items():
                    self.assertEqual(archive.read(name), data)
                log = archive.read(EXPORT_LOG_NAME).decode('utf-8')
            self.assertIn('export_mode=full', log)
            self.assertIn('max_file_size_bytes=unlimited', log)
            self.assertIn('total_runtime_seconds=60', log)


if __name__ == '__main__':
    unittest.main()
