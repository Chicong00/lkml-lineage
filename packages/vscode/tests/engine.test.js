const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { Engine } = require('../engine');

// The lkml-lineage that `uv sync` installed for this checkout
const ENVIRONMENT = process.env.UV_PROJECT_ENVIRONMENT || path.join(__dirname, '../../../.venv');
const REAL = path.join(ENVIRONMENT, 'bin/lkml-lineage');
const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'lkml-é-'));
process.env.LKML_LINEAGE_CACHE_DIR = path.join(folder, 'cache');
fs.writeFileSync(path.join(folder, 'manifest.lkml'), '');
fs.writeFileSync(path.join(folder, 'm.model.lkml'), 'view: ünï { dimension: a {}\n dimension: b { sql: ${a} ;; } }\n');
const script = (name, text) => {
  const file = path.join(folder, name);
  fs.writeFileSync(file, `#!/bin/sh\n${text}\n`, { mode: 0o755 });
  return file;
};

test('answers, also to questions asked together', async () => {
  const engine = new Engine(REAL, () => {});
  const file = path.join(folder, 'm.model.lkml');
  const [one, two] = await Promise.all([1, 2].map((line) => engine.ask('graph/at', { file, line })));
  assert.deepEqual([one.ids, two.ids], [['model:m.view:ünï.dimension:a'], ['model:m.view:ünï.dimension:b']]);
  await assert.rejects(engine.ask('graph/lineage', { id: 'nope' }), /no object with the id nope/);
  engine.stop();
});
test('not installed', async () => {
  await assert.rejects(new Engine('/nope/lkml-lineage', () => {}).ask('x', {}), { action: 'install' });
});
test('too old', async () => {
  const old = script('old', 'echo "usage: lkml-lineage" >&2; exit 2');
  await assert.rejects(new Engine(old, () => {}).ask('x', {}), { action: 'update' });
});
test('stops: every question gets an answer, and it does not start again by itself', async () => {
  const log = [];
  const engine = new Engine(script('dies', 'exit 1'), (text) => log.push(text));
  await assert.rejects(engine.ask('x', {}), { action: 'restart' });
  await assert.rejects(engine.ask('x', {}), { action: 'restart' });
  assert.equal(log.filter((t) => t.startsWith('Started')).length, 1);
});
test('a broken or old copy is skipped when another one works', async () => {
  for (const bad of ['echo "ModuleNotFoundError: x" >&2; exit 1', 'echo "usage: x" >&2; exit 2']) {
    const engine = new Engine('', () => {});
    engine.programs = [script('bad', bad), '/nope', REAL];
    const found = await engine.ask('graph/at', { file: path.join(folder, 'm.model.lkml'), line: 1 });
    assert.equal(found.ids.length, 1);
    engine.stop();
  }
});
test('the reason is shown when no copy works', async () => {
  const engine = new Engine('', () => {});
  engine.programs = [script('bad', 'echo "one\nModuleNotFoundError: x" >&2; exit 1'), '/nope'];
  await assert.rejects(engine.ask('x', {}), /exit code 1\): ModuleNotFoundError: x$/);
});
test('stopping later is reported', async () => {
  const engine = new Engine(REAL, () => {});
  await engine.ask('initialize', { protocol: 1 });
  engine.process.kill('SIGKILL');
  await new Promise((r) => setTimeout(r, 200));
  await assert.rejects(engine.ask('x', {}), { action: 'restart' });
});
