#!/usr/bin/env python3
"""W07 A 线 unittest 结构化逐项计时适配器（只读，不修改生产者测试）。

由 W07 采集器以 `python3 -B tools/w07-py-unittest-adapter.py <dir> <pattern>` 调用；
按真实 unittest 发现并执行测试，输出 JSON（用例名仅输出 SHA-256，不输出原始名称/错误/堆栈）。
"""
import contextlib
import hashlib
import io
import json
import sys
import time
import unittest


class TimedResult(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.records = []
        self._starts = {}
        self._outcomes = {}
        self.missing_outcomes = 0
        self.unattributed = 0

    def startTest(self, test):
        super().startTest(test)
        name = test.id()
        self._starts[name] = time.perf_counter_ns()
        self._outcomes[name] = []

    def _mark(self, test, outcome):
        name = test.id()
        if name not in self._outcomes:
            self.unattributed += 1
            return
        self._outcomes[name].append(outcome)

    def addSuccess(self, test):
        super().addSuccess(test)
        self._mark(test, 'passed')

    def addError(self, test, err):
        super().addError(test, err)
        self._mark(test, 'failed')

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._mark(test, 'failed')

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._mark(test, 'skipped')

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self._mark(test, 'skipped')

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self._mark(test, 'failed')

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            self._mark(test, 'failed')

    def stopTest(self, test):
        super().stopTest(test)
        name = test.id()
        start = self._starts.pop(name, None)
        outcomes = self._outcomes.pop(name, None)
        if start is None or outcomes is None:
            self.unattributed += 1
            return
        duration_ns = max(1, time.perf_counter_ns() - start)
        if 'failed' in outcomes:
            status = 'failed'
        elif 'skipped' in outcomes:
            status = 'skipped'
        elif 'passed' in outcomes:
            status = 'passed'
        else:
            self.missing_outcomes += 1
            status = 'failed'
        self.records.append({
            'nameHash': hashlib.sha256(name.encode('utf-8')).hexdigest(),
            'status': status,
            'durationMs': duration_ns / 1_000_000.0,
        })


def main():
    out = sys.__stdout__
    if len(sys.argv) != 3:
        out.write(json.dumps({'format': 'w07-py-unittest/v1', 'complete': False, 'error': 'bad-args'}))
        return 1
    start_dir, pattern = sys.argv[1], sys.argv[2]
    try:
        suite = unittest.defaultTestLoader.discover(start_dir=start_dir, pattern=pattern)
        result = TimedResult()
        sink = io.StringIO()
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            suite.run(result)
        passed = sum(1 for item in result.records if item['status'] == 'passed')
        failed = sum(1 for item in result.records if item['status'] == 'failed')
        skipped = sum(1 for item in result.records if item['status'] == 'skipped')
        summary_failed = len(result.failures) + len(result.errors) + len(result.unexpectedSuccesses)
        summary_skipped = len(result.skipped) + len(result.expectedFailures)
        complete = (
            result.unattributed == 0
            and result.missing_outcomes == 0
            and len(result.records) == result.testsRun
            and failed == summary_failed
            and skipped == summary_skipped
            and passed + failed + skipped == result.testsRun
            and all(
                isinstance(item['durationMs'], (int, float)) and item['durationMs'] > 0
                for item in result.records
            )
        )
        payload = {
            'format': 'w07-py-unittest/v1',
            'complete': complete,
            'testsRun': result.testsRun,
            'passed': passed,
            'failed': failed,
            'skipped': skipped,
            'summary': {
                'failures': len(result.failures),
                'errors': len(result.errors),
                'skipped': len(result.skipped),
                'expectedFailures': len(result.expectedFailures),
                'unexpectedSuccesses': len(result.unexpectedSuccesses),
                'unattributed': result.unattributed,
                'missingOutcomes': result.missing_outcomes,
            },
            'tests': result.records,
        }
        out.write(json.dumps(payload, ensure_ascii=False, separators=(',', ':')))
        out.flush()
        return 0 if complete and failed == 0 else 1
    except Exception:
        out.write(json.dumps({'format': 'w07-py-unittest/v1', 'complete': False, 'error': 'adapter-failed'}))
        out.flush()
        return 1


if __name__ == '__main__':
    sys.exit(main())
