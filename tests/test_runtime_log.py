import json
import os
import subprocess
import tempfile
import textwrap
import threading
import unittest
import sys
from pathlib import Path
from unittest import mock

import child_protocol as cp   # test-only child protocol (tests/, stdlib)

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
SOURCE = ROOT / 'versions' / f'v{VERSION}' / 'source'

if __name__ == '__main__':               # fresh child: active source only
    sys.path.insert(0, str(SOURCE))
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


class ErrorLogTests(unittest.TestCase):
    """RUNTIME-LOG-01: unexpected errors, crashes and sessions that never ended."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.printed = []
        for owner in (sys, threading):
            patch = mock.patch.object(owner, 'excepthook', lambda *a: self.printed.append(a))
            patch.start()
            self.addCleanup(patch.stop)

    def open(self):
        log = RuntimeLog(self.root)
        self.addCleanup(log.finish)
        log.capture_errors()
        return log

    def events(self, log, *names):
        rows = [json.loads(line) for line in log.path.read_text(encoding='utf-8').splitlines()]
        return [r for r in rows if r['event'].startswith(names)]

    def session(self, code):
        """A session of another process that runs ``code`` and does not end in order."""
        return subprocess.Popen(
            [sys.executable, '-B', '-c', textwrap.dedent(f"""
                import faulthandler, os, sys
                sys.path.insert(0, {str(SOURCE)!r})
                from core.runtime_log import RuntimeLog
                log = RuntimeLog({str(self.root)!r})
                log.capture_errors()
                log.event('stl_loaded', triangles=12)
                print('ready', flush=True)
                """) + code], stdout=subprocess.PIPE, stdin=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True)

    def crash_files(self):
        return sorted(p.name for p in self.root.glob('*crash*'))

    def test_error_is_written_once_with_its_story(self):
        log = self.open()
        log.state_source = lambda: {'model': 'kocka.stl'}
        for i in range(20):
            log.action(f'gomb {i}')

        def fail(text):
            raise ValueError(text)
        for i in range(120):
            try:
                fail(f'rossz {i}')                  # the text differs, the place does not
            except ValueError as exc:
                sys.excepthook(type(exc), exc, exc.__traceback__)
        self.assertEqual(len(self.printed), 120)    # the terminal still shows every one
        first, *repeated = self.events(log, 'application_error')
        self.assertEqual([r['count'] for r in repeated], [10, 100])
        self.assertEqual(first['message'], 'Programhiba: ValueError: rossz 0')
        self.assertIn('fail', first['where'])
        self.assertEqual(first['traceback'][-1], 'ValueError: rossz 0')
        self.assertEqual(len(first['recent_actions']), 12)
        self.assertTrue(first['recent_actions'][-1].endswith('gomb 19'))
        self.assertEqual(first['state'], {'model': 'kocka.stl'})

    def test_error_of_a_thread_is_written_without_touching_the_window(self):
        log = self.open()
        log.state_source = mock.Mock(return_value={})
        thread = threading.Thread(target=lambda: {}['hiányzik'])
        thread.start()
        thread.join()
        [event] = self.events(log, 'application_error')
        self.assertEqual((event['error_type'], event['state']), ('KeyError', None))
        log.state_source.assert_not_called()

    def test_faults_of_the_report_itself_are_harmless(self):
        log = self.open()
        log.state_source = mock.Mock(side_effect=RuntimeError('az ablak már nincs'))
        sys.excepthook(ValueError, ValueError('x'), None)
        [event] = self.events(log, 'application_error')
        self.assertIn('az ablak már nincs', event['state']['unavailable'])
        with mock.patch.object(log, 'event', side_effect=TypeError('x')):
            sys.excepthook(OSError, OSError('y'), None)
        sys.excepthook(KeyboardInterrupt, KeyboardInterrupt(), None)
        self.assertEqual(len(self.printed), 3)
        self.assertEqual(len(self.events(log, 'application_error')), 1)

    def test_session_that_ends_in_order_leaves_no_trace(self):
        self.open().finish()
        second = self.open()
        self.assertEqual(self.events(second, 'previous_session'), [])
        self.assertEqual(self.crash_files(), ['slicer_runtime-crash-0002.log'])   # in use
        second.finish()
        self.assertEqual(self.crash_files(), [])

    def test_crash_is_reported_by_the_next_session_only(self):
        child = self.session('faulthandler._sigabrt()')
        child.communicate(timeout=60)
        self.assertNotEqual(child.returncode, 0)
        log = self.open()
        [event] = self.events(log, 'previous_session_unfinished')
        self.assertEqual(event['log'], 'slicer_runtime_0001.log')
        self.assertEqual(event['message'], 'Az előző futás összeomlott.')
        self.assertEqual(event['last_event']['event'], 'stl_loaded')
        self.assertTrue(any('Abort' in line for line in event['crash']))
        log.finish()
        self.assertEqual(self.crash_files(), ['slicer_runtime-crash-0001.log'])   # kept
        self.assertEqual(self.events(self.open(), 'previous_session'), [])

    def test_killed_session_is_reported_but_not_one_that_still_runs(self):
        child = self.session('sys.stdin.read()')
        try:
            self.assertEqual(child.stdout.readline(), 'ready\n')
            running = self.open()
            self.assertEqual(self.events(running, 'previous_session'), [])
            os.unlink(running.path)                         # the next one looks at the child
        finally:
            child.kill()
            child.communicate(timeout=60)
        log = self.open()
        [event] = self.events(log, 'previous_session_unfinished')
        self.assertIsNone(event['crash'])
        self.assertIn('nem zárult le rendesen', event['message'])
        self.assertEqual(event['last_event']['triangles'], 12)
        self.assertNotIn('slicer_runtime-crash-0001.log', self.crash_files())

    def test_session_that_froze_to_the_end_is_called_frozen(self):
        for name, frozen in (('window_frozen', True), ('window_recovered', False)):
            child = self.session("log.event('window_frozen')\n"
                                 f"log.event({name!r})\nlog.event('x')\nos._exit(1)")
            child.communicate(timeout=60)
            log = self.open()
            [event] = self.events(log, 'previous_session_unfinished')
            self.assertEqual('lefagyott' in event['message'], frozen)
            self.assertEqual('nem zárult le rendesen (' in event['message'], not frozen)
            log.finish()


CHILD_CASES = ('RuntimeLogTests', 'ErrorLogTests')


class ActiveRuntimeLogTests(unittest.TestCase):
    """Run the suite in a fresh interpreter on the active source (discover safety)."""

    def test_active_runtime_log(self):
        cp.verify_child(self, __file__, timeout=600)


def load_tests(loader, _tests, _pattern):
    return cp.load_tests(globals(), loader, ActiveRuntimeLogTests, CHILD_CASES)


if __name__ == '__main__':
    cp.main(globals(), ActiveRuntimeLogTests, CHILD_CASES)
