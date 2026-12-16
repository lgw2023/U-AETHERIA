import test from 'node:test';

test('受控延迟用例（仅用于超时/取消与清理验证）', async () => {
  await new Promise((resolve) => setTimeout(resolve, 2000));
});
