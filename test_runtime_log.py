import json
import tempfile
import unittest
from pathlib import Path

from core.runtime_log import RuntimeLog


class RuntimeLogTests(unittest.TestCase):
    def test_session_log_contains_full_runtime_event(self):
        with tempfile.TemporaryDirectory() as directory:
            filename = Path(directory) / 'slicer_runtime.log'
            log = RuntimeLog(filename)
            log.event('stl_loaded', triangles=12)
            log.finish('test')

            events = [json.loads(line) for line in
                      filename.read_text(encoding='utf-8').splitlines()]

        self.assertEqual(events[0]['event'], 'session_started')
        self.assertEqual(events[1], {
            'event': 'stl_loaded',
            'timestamp_utc': events[1]['timestamp_utc'],
            'triangles': 12,
        })
        self.assertEqual(events[-1]['event'], 'session_finished')
        self.assertEqual(events[-1]['reason'], 'test')
        self.assertGreaterEqual(events[-1]['duration_seconds'], 0.0)

    def test_directory_logger_allocates_next_number_for_each_session(self):
        with tempfile.TemporaryDirectory() as directory:
            first = RuntimeLog(directory)
            first.finish('first')
            second = RuntimeLog(directory)
            second.finish('second')

            names = sorted(path.name for path in Path(directory).glob('*.log'))

        self.assertEqual(names, ['slicer_runtime_0001.log',
                                 'slicer_runtime_0002.log'])


if __name__ == '__main__':
    unittest.main()
