import io
import unittest
from contextlib import redirect_stdout

from muvluv_assistant.runtime_log import log, timestamp_lines


class RuntimeLogTests(unittest.TestCase):
    def test_cli_multiline_and_error_stream_have_timestamps(self):
        output = io.StringIO()
        log("one\ntwo", file=output)
        for line in output.getvalue().splitlines():
            self.assertRegex(line, r"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\] (one|two)$")

    def test_worker_transport_keeps_status_prefix_for_parser(self):
        output = io.StringIO()
        output.structured_logs = True
        from unittest.mock import Mock
        from muvluv_assistant.diagnostics import LogTee
        collector = Mock()
        with redirect_stdout(LogTee(output, collector, "stdout")):
            log("推图状态：战斗中")
        collector.record.assert_called_once_with("task_log", stream="stdout", text="推图状态：战斗中")
        self.assertEqual(output.getvalue(), "推图状态：战斗中\n")
        self.assertRegex(timestamp_lines(output.getvalue().rstrip()), r"^\[.*\] 推图状态：战斗中$")
