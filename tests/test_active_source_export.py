import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE_EXPORT = ROOT / 'versions' / f'v{VERSION}' / 'source' / 'export_source.py'


def _load_exporter():
    spec = importlib.util.spec_from_file_location('active_source_export', SOURCE_EXPORT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ActiveSourceExportTests(unittest.TestCase):
    def test_active_source_zip_contains_source_and_log(self):
        exporter = _load_exporter()
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'active-source.zip'
            exporter.create_archive(output)
            with zipfile.ZipFile(output) as archive:
                names = set(archive.namelist())
                log = archive.read('export.log').decode('utf-8')
                version = archive.read('VERSION').decode('utf-8').strip()

        self.assertEqual(version, VERSION)
        self.assertIn('main.py', names)
        self.assertIn('core/ui/main_window.py', names)
        self.assertIn('core/slicer.py', names)
        self.assertNotIn('core/optimization.py', names)
        self.assertIn('export_source.py', names)
        self.assertIn('files_included=', log)
        self.assertIn('- main.py', log)

    def test_active_source_export_can_attach_sanitized_runtime_log(self):
        exporter = _load_exporter()
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            runtime = directory / 'slicer_runtime_9999.log'
            runtime.write_text(
                '{"event":"test","password":"secret","path":"/Users/demo/file"}\n',
                encoding='utf-8')
            output = directory / 'active-source-with-log.zip'
            exporter.create_archive(output, runtime_log=runtime)
            with zipfile.ZipFile(output) as archive:
                names = set(archive.namelist())
                attached = archive.read(
                    'runtime/slicer_runtime_9999.log').decode('utf-8')
        self.assertIn('runtime/slicer_runtime_9999.log', names)
        self.assertIn('<REDACTED>', attached)
        self.assertNotIn('secret', attached)
        self.assertNotIn('/Users/demo', attached)


if __name__ == '__main__':
    unittest.main()
