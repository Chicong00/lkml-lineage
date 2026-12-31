const test = require('node:test');
const assert = require('node:assert');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const Module = require('node:module');
const os = require('node:os');
const path = require('node:path');

// The lkml-lineage that `uv sync` installed for this checkout
const ENVIRONMENT = process.env.UV_PROJECT_ENVIRONMENT || path.join(__dirname, '../../../.venv');
const REAL = path.join(ENVIRONMENT, 'bin/lkml-lineage');
const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'lkml-'));
process.env.LKML_LINEAGE_CACHE_DIR = path.join(folder, '.git/cache');

/** A window with no folder open: VS Code then reports saves, but its file watchers report nothing. */
function open(file) {
  const on = {};
  const event = (name) => (handler) => ((on[name] = handler), { dispose() {} });
  const silent = () => ({ dispose() {} });
  const editor = {
    document: { uri: { scheme: 'file', fsPath: file }, fileName: file, isDirty: false },
    selection: { active: { line: 0 } },
  };
  const vscode = {
    Uri: { joinPath: (...parts) => parts.join('/') },
    TextEditorSelectionChangeKind: {},
    workspace: {
      getConfiguration: () => ({ get: () => REAL }),
      createFileSystemWatcher: () => ({ onDidChange: silent, onDidCreate: silent, onDidDelete: silent }),
      onDidSaveTextDocument: event('save'),
      onDidChangeConfiguration: silent,
    },
    window: {
      activeTextEditor: editor,
      createOutputChannel: () => ({ appendLine() {} }),
      registerWebviewViewProvider: (id, provider) => (on.view = provider),
      onDidChangeActiveTextEditor: silent,
      onDidChangeTextEditorSelection: silent,
    },
    commands: { registerCommand: silent },
  };
  const load = Module._load;
  Module._load = (name, ...rest) => (name === 'vscode' ? vscode : load(name, ...rest));
  const subscriptions = [];
  try {
    require('../extension').activate({ extensionUri: '', workspaceState: { get: () => null }, subscriptions });
  } finally {
    Module._load = load;
  }
  const posted = [];
  let received;
  on.view.resolveWebviewView({
    visible: true,
    webview: {
      postMessage: (message) => posted.push(message),
      onDidReceiveMessage: (handler) => (received = handler),
      asWebviewUri: (uri) => uri,
    },
    onDidChangeVisibility: silent,
    onDidDispose: silent,
  });
  return {
    send: (message) => received(message),
    save: () => on.save?.(editor.document),
    async next(type) {
      for (let tries = 0; tries < 200; tries++) {
        const found = posted.findIndex((message) => message.type === type);
        if (found >= 0) return posted.splice(0, found + 1)[found];
        await new Promise((resolve) => setTimeout(resolve, 50));
      }
      throw new Error(`No '${type}' message`);
    },
    close: () => subscriptions.forEach((item) => item?.dispose?.()),
  };
}

test('the changes are updated on save when no folder is open', async (t) => {
  const file = path.join(folder, 'orders.view.lkml');
  fs.writeFileSync(path.join(folder, 'shop.model.lkml'), 'include: "*.view"\nexplore: orders {}\n');
  fs.writeFileSync(file, 'view: orders {\n  dimension: id {}\n}\n');
  const git = (...args) =>
    execFileSync('git', ['-c', 'user.name=t', '-c', 'user.email=t@example.com', ...args], { cwd: folder });
  git('init', '-q', '-b', 'main');
  git('add', '.');
  git('commit', '-q', '-m', 'one');

  const window = open(file);
  t.after(window.close);
  window.send({ type: 'mode', mode: 'changes' });
  assert.equal((await window.next('changes')).found.changed, 0);

  fs.writeFileSync(file, 'view: orders {\n  dimension: id { type: number }\n}\n');
  window.save();
  assert.equal((await window.next('changes')).found.changed, 1);
});
