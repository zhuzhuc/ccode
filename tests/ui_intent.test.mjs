import test from 'node:test';
import assert from 'node:assert/strict';
import '../src/ccode/static/intent.js';
const classify = globalThis.CCodeIntent.classifyMessage;
for (const phrase of ['不要扫描，先解释一下扫描流程', '扫描是什么？', 'How does a scan work?', 'Do not scan this', '解释弱口令爆破', '怎么解析图片']) {
  test(`informational: ${phrase}`, () => assert.deepEqual(classify(phrase, 'image'), { action: 'chat', useTools: false }));
}
for (const phrase of ['扫描目标', '开始扫描', 'scan target', '扫描 http://127.0.0.1:8080']) {
  test(`explicit scan: ${phrase}`, () => assert.equal(classify(phrase).action, 'scan'));
}
test('document parsing never routes to LSB', () => assert.equal(classify('解析文件', 'doc').action, 'file'));
test('LSB requires both an explicit request and image', () => {
  assert.equal(classify('提取LSB', 'image').action, 'lsb');
  assert.equal(classify('提取LSB', 'doc').action, 'chat');
  assert.equal(classify('解析图片', 'image').action, 'image');
});
test('password keyword alone does not execute a scanner', () => assert.equal(classify('password manager').action, 'chat'));
for (const phrase of [
  '我的电脑配置是什么？',
  '我电脑是什么配置？',
  '我的显卡是什么型号？',
  '桌面上有哪些文件？',
  '8080 端口被哪个进程占用了？',
  'What is my PC hardware?',
]) {
  test(`live local inspection uses tools: ${phrase}`, () => assert.deepEqual(classify(phrase), { action: 'chat', useTools: true }));
}
test('explicit refusal still disables tools on local query', () => {
  assert.deepEqual(classify('不要查我电脑配置，只解释一下什么是 CPU'), { action: 'chat', useTools: false });
});
for (const phrase of [
  '帮我建一个文件夹叫 test，好吗？',
  '帮我排查一下为什么 8080 端口起不来？',
  '把桌面上的旧日志删掉可以吗？',
  'Can you check why the server failed and fix it?',
]) {
  test(`delegated action keeps tools even with question wording: ${phrase}`, () => {
    assert.deepEqual(classify(phrase), { action: 'chat', useTools: true });
  });
}
