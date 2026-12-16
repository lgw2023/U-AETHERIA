import fs from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';

const sentinelFile = JSON.parse(
  fs.readFileSync(new URL('./privacy-sentinels.json', import.meta.url), 'utf8')
);
const s = sentinelFile.sentinels;

// 虚构哨兵输出：用于验证采集器默认丢弃原始 stdout/stderr；不含任何真实数据。
process.stdout.write(s[1] + ' raw-stdout\n');
process.stderr.write(s[3] + ' raw-stderr\n');

test(s[0] + ' 合成通过用例', () => {
  console.log(s[1] + ' console-log-sentinel');
  console.error(s[3] + ' console-error-sentinel');
  assert.equal(1 + 1, 2);
});

test(s[0] + ' 合成失败用例', () => {
  const envValue = process.env.SYNTH_W04_PRIVACY_ENV || s[5];
  throw new Error(s[2] + ' ' + s[6] + ' env=' + envValue);
});

test(s[0] + ' 合成跳过用例', { skip: s[4] }, () => {
  throw new Error(s[2] + ' should-not-run');
});
