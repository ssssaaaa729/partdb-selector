"""Local orchestration safety; no browser, subprocess server, or external HTTP."""
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

SPEC = importlib.util.spec_from_file_location(
    'stock_acceptance_runner', Path(__file__).resolve().parents[1] / 'run_stock_acceptance.py')
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


class AcceptanceRunnerTests(unittest.TestCase):
    def test_inherited_credentials_targets_and_write_flags_are_removed(self):
        with patch.dict(runner.os.environ, {
            'SELECTOR_STOCK_WRITE_ENABLED': 'true', 'PARTDB_READONLY_TOKEN': 'synthetic-secret',
            'PARTDB_BASE_URL': 'https://not-a-local-target.invalid', 'VITE_API_PROXY_TARGET': 'unsafe',
            'selector_demo_mode': 'false', 'PATH': 'keep-runtime',
        }, clear=True):
            env = runner.clean_environment()
        self.assertEqual(env['PATH'], 'keep-runtime')
        self.assertFalse(any(key.upper().startswith(('SELECTOR_', 'PARTDB_', 'VITE_')) for key in env))
        self.assertEqual(env['PYTHONIOENCODING'], 'utf-8')

    def test_readiness_does_not_probe_an_exited_server(self):
        process = Mock()
        process.poll.return_value = 1
        with patch.object(runner, 'build_opener') as opener:
            with self.assertRaisesRegex(RuntimeError, 'exited'):
                runner.wait_ready('http://127.0.0.1:18008/api/healthz', process)
        opener.return_value.open.assert_not_called()

    def test_stop_only_terminates_a_running_owned_process(self):
        process = Mock()
        process.poll.return_value = 0
        runner.stop(process)
        process.terminate.assert_not_called()
        process.poll.return_value = None
        runner.stop(process)
        process.terminate.assert_called_once()
        process.wait.assert_called_once_with(timeout=10)

    def test_ports_are_validated_before_tests_or_servers(self):
        for args in [['--api-port', '80'], ['--api-port', '15108'], ['--web-port', '65536']]:
            with self.subTest(args=args), patch.object(sys, 'argv', ['runner', *args]):
                with self.assertRaises(SystemExit) as raised:
                    runner.main()
                self.assertEqual(raised.exception.code, 2)


if __name__ == '__main__':
    unittest.main()
