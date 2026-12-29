// @ts-check
'use strict';

// Shows the lineage of what the cursor is on, and the changes of the branch

const crypto = require('crypto');
const vscode = require('vscode');
const { Engine, EngineError } = require('./engine');

const VIEW = 'lkmlLineage.lineage';
const GUIDE = 'https://github.com/Chicong00/lkml-lineage/blob/main/docs/usage/install.md';
const HINT = 'Put the cursor on a model, explore, view, field or dashboard.';

/** @param {vscode.ExtensionContext} context */
function activate(context) {
  const output = vscode.window.createOutputChannel('LookML Lineage');
  const lineage = new Lineage(context.extensionUri, context.workspaceState, (text) => output.appendLine(text));
  const watcher = vscode.workspace.createFileSystemWatcher('**/*.{lkml,lookml}');
  // A commit or another branch can change what is compared, without changing a file
  const git = vscode.workspace.createFileSystemWatcher('**/.git/{HEAD,logs/HEAD}');
  const changed = () => lineage.filesChanged();
  const moved = () => lineage.gitChanged();
  // The watchers see only the open folders, and there can be none
  const saved = vscode.workspace.onDidSaveTextDocument(({ uri }) => {
    if (uri.scheme === 'file' && /\.(lkml|lookml)$/.test(uri.fsPath)) changed();
  });
  context.subscriptions.push(
    output,
    lineage,
    watcher,
    watcher.onDidChange(changed),
    watcher.onDidCreate(changed),
    watcher.onDidDelete(changed),
    saved,
    git,
    git.onDidChange(moved),
    git.onDidCreate(moved),
    vscode.window.registerWebviewViewProvider(VIEW, lineage, {
      webviewOptions: { retainContextWhenHidden: true },
    }),
    vscode.window.onDidChangeActiveTextEditor(() => lineage.cursorMoved()),
    vscode.window.onDidChangeTextEditorSelection((event) => lineage.cursorMoved(event.kind)),
    vscode.commands.registerCommand('lkmlLineage.show', () =>
      vscode.commands.executeCommand(`${VIEW}.focus`, { preserveFocus: true })
    ),
    vscode.commands.registerCommand('lkmlLineage.restart', () => lineage.restart()),
    vscode.workspace.onDidChangeConfiguration((event) => {
      if (event.affectsConfiguration('lkmlLineage')) lineage.restart();
    })
  );
}

class Lineage {
  /** @param {vscode.Uri} folder @param {vscode.Memento} memory @param {(text: string) => void} log */
  constructor(folder, memory, log) {
    this.folder = folder;
    this.memory = memory;
    this.log = log;
    this.engine = this.newEngine();
    /** @type {vscode.WebviewView | null} */
    this.view = null;
    /** @type {'lineage' | 'changes'} */
    this.mode = 'lineage';
    this.file = ''; // the last LookML file, which says which project to compare
    this.isCounted = false;
    this.follow = true;
    // How many links to follow; null for all. A model starts with only its explores
    /** @type {Record<string, {up: number | null, down: number | null}>} */
    this.depths = { model: { up: 1, down: 1 }, other: { up: 2, down: 2 } };
    /** @type {string[]} one id for each model that includes the file */
    this.ids = [];
    this.focus = '';
    /** @type {Set<string>} the views whose fields are all shown */
    this.opened = new Set();
    this.version = 0;
    this.model = '';
    /** @type {string[]} */
    this.unreadable = [];
    /** @type {Map<string, {path: string, line: number}>} */
    this.places = new Map();
    this.jumpedTo = '';
    this.isOpening = false;
    this.latest = 0;
    /** @type {NodeJS.Timeout | undefined} */
    this.timer = undefined;
  }

  newEngine() {
    const configured = vscode.workspace.getConfiguration('lkmlLineage').get('enginePath', '');
    return new Engine(configured, this.log);
  }

  dispose() {
    clearTimeout(this.timer);
    this.engine.stop();
  }

  restart() {
    this.engine.stop();
    this.engine = this.newEngine();
    this.focus = '';
    this.isCounted = false;
    this.later(() => this.refresh());
  }

  /** @param {vscode.WebviewView} view */
  resolveWebviewView(view) {
    this.view = view;
    const media = vscode.Uri.joinPath(this.folder, 'media');
    view.webview.options = { enableScripts: true, localResourceRoots: [media] };
    view.webview.onDidReceiveMessage((message) => this.received(message));
    view.onDidChangeVisibility(() => this.later(() => (this.mode === 'changes' ? this.refresh() : this.atCursor())));
    view.onDidDispose(() => (this.view = null));
    view.webview.html = page(view.webview, media);
  }

  /** @param {any} message */
  received(message) {
    if (message.type === 'ready') this.later(() => this.refresh());
    if (message.type === 'mode') {
      this.mode = message.mode;
      this.later(() => this.refresh(), 0);
    }
    if (message.type === 'base') {
      this.memory.update('base', message.base);
      this.later(() => this.showChanges(), 0);
    }
    if (message.type === 'copy') this.copy(message.base);
    if (message.type === 'search') this.search(message.text);
    if (message.type === 'open') this.open(message.id);
    if (message.type === 'focus') {
      this.ids = [message.id];
      this.mode = 'lineage';
      this.jumpedTo = cursor()?.key ?? ''; // keep it until the cursor moves
      this.later(() => this.show(message.id));
    }
    if (message.type === 'model') {
      this.model = modelOf(message.id);
      this.later(() => (this.mode === 'changes' ? this.showChanges() : this.show(message.id)));
    }
    if (message.type === 'depth') {
      this.depths[levelOf(this.focus)] = { up: message.up, down: message.down };
      if (this.focus) this.later(() => this.show(this.focus));
    }
    if (message.type === 'fields') {
      if (message.all) this.opened.add(message.id);
      else this.opened.delete(message.id);
      if (this.focus) this.later(() => this.show(this.focus));
    }
    if (message.type === 'follow') {
      this.follow = message.on;
      this.cursorMoved();
    }
    if (message.type === 'restart') this.restart();
    if (message.type === 'guide') vscode.env.openExternal(vscode.Uri.parse(GUIDE));
  }

  /** @param {vscode.TextEditorSelectionChangeKind | undefined} [kind] */
  cursorMoved(kind) {
    const byHand =
      kind === vscode.TextEditorSelectionChangeKind.Mouse ||
      kind === vscode.TextEditorSelectionChangeKind.Keyboard;
    // Clicking a box moves the cursor there, but the graph should stay
    const place = cursor();
    if (this.isOpening || !place || (!byHand && place.key === this.jumpedTo)) return;
    this.jumpedTo = '';
    if (this.follow && this.mode === 'lineage') this.later(() => this.atCursor());
  }

  filesChanged() {
    this.engine.tell('workspace/filesChanged');
    this.gitChanged();
  }

  gitChanged() {
    this.isCounted = false;
    this.later(() => this.refresh(), 300);
  }

  async refresh() {
    await (this.mode === 'changes' ? this.showChanges() : this.atCursor(true));
  }

  /** Only the last call counts. @param {() => Promise<void>} action */
  later(action, delay = 100) {
    clearTimeout(this.timer);
    this.timer = setTimeout(async () => {
      if (!this.view?.visible) return;
      try {
        await action();
        if (!this.isCounted) await this.count();
      } catch (error) {
        const known = error instanceof EngineError;
        if (!known) this.log(String(error instanceof Error ? error.stack : error));
        this.focus = '';
        this.isCounted = true; // until something changes: it would fail again
        this.post({ type: 'message', mode: this.mode, text: String(error.message), action: known && error.action });
      }
    }, delay);
  }

  /** @param {boolean} [again] also when nothing seems to have changed */
  async atCursor(again = false) {
    const call = ++this.latest;
    const place = cursor();
    const isFollowing = this.follow && place && place.key !== this.jumpedTo;
    if (!isFollowing && !this.focus) return this.post({ type: 'message', text: HINT });
    if (!isFollowing) return again ? this.show(this.focus) : undefined;
    // The engine reads the saved file, whose lines can be others
    if (place.isDirty) return this.note('Save the file to update the lineage.');

    if (place.path !== this.file) {
      this.file = place.path;
      this.isCounted = false; // it can be in another project
    }
    const found = await this.engine.ask('graph/at', { file: place.path, line: place.line });
    if (call !== this.latest) return undefined;
    this.unreadable = found.unreadable;
    if (!found.ids.length) {
      if (found.message) {
        this.focus = '';
        return this.post({ type: 'message', text: `${found.message}.` });
      }
      if (!this.focus) return this.post({ type: 'message', text: HINT });
      return found.version === this.version ? this.note('') : this.show(this.focus);
    }
    this.ids = found.ids;
    const id = found.ids.find((/** @type {string} */ i) => modelOf(i) === this.model) ?? found.ids[0];
    if (!again && id === this.focus && found.version === this.version) return this.note('');
    return this.show(id);
  }

  /** @param {string} id */
  async show(id) {
    const call = ++this.latest;
    const depth = this.depths[levelOf(id)];
    if (id !== this.focus) this.opened.clear();
    const opened = [...this.opened];
    const found = await this.engine.ask('graph/lineage', { id, ...depth, open: opened });
    if (call !== this.latest) return;
    this.focus = id;
    this.model = modelOf(id); // stay in it when the next file is in several models
    this.version = found.version;
    this.keepPlaces(found.nodes);
    this.post({
      type: 'lineage',
      lineage: found,
      models: this.ids.map((key) => ({ id: key, name: modelOf(key) })),
      ...depth,
      opened,
      follow: this.follow,
      unreadable: this.unreadable,
    });
  }

  /** The number of changes on the tab, and their marks in the lineage. */
  async count() {
    if (!this.file) return;
    this.isCounted = true;
    const found = await this.changes();
    this.post({ type: 'statuses', changed: found.changed ?? null, statuses: found.statuses ?? {} });
  }

  /** @returns {Promise<any>} */
  changes() {
    const model = this.model ? `model:${this.model}` : null;
    return this.engine.ask('graph/changes', { file: this.file, base: this.memory.get('base') ?? null, model });
  }

  async showChanges() {
    const call = ++this.latest;
    this.file ||= cursor()?.path ?? '';
    if (!this.file) {
      return this.post({ type: 'message', mode: 'changes', text: 'Open a LookML file to see the changes of its project.' });
    }
    this.isCounted = true;
    const found = await this.changes();
    if (call !== this.latest) return undefined;
    this.keepPlaces(found.nodes ?? []);
    return this.post({ type: 'changes', found });
  }

  /** Puts the text for a pull request on the clipboard. @param {string} base */
  async copy(base) {
    try {
      const { text, uncommitted } = await this.engine.ask('graph/pullRequest', { file: this.file, base });
      await vscode.env.clipboard.writeText(text);
      const missing = uncommitted.length
        ? `The copied text does not include changes that are not committed: ${uncommitted.join(', ')}`
        : '';
      this.post({ type: 'note', done: 'Copied. Paste it in the description of the pull request.', text: missing });
    } catch (error) {
      this.note(`Not copied: ${error.message}`);
    }
  }

  /** @param {string} text */
  async search(text) {
    this.file ||= cursor()?.path ?? '';
    if (!this.file) return this.post({ type: 'found', text, problem: 'Open a LookML file first.' });
    try {
      const { found, total } = await this.engine.ask('graph/search', { file: this.file, text });
      return this.post({ type: 'found', text, found, total });
    } catch (error) {
      return this.post({ type: 'found', text, problem: String(error.message) });
    }
  }

  /** Where a click goes. @param {any[]} nodes */
  keepPlaces(nodes) {
    this.places = new Map(nodes.filter((n) => n.place).map((n) => [n.id, n.place]));
  }

  /** @param {string} id */
  async open(id) {
    const place = this.places.get(id);
    if (!place) return;
    const uri = vscode.Uri.file(place.path);
    const start = new vscode.Position(place.line - 1, 0);
    this.jumpedTo = `${uri.fsPath}:${place.line}`;
    this.isOpening = true; // until then, the file can show an older position
    const shown = vscode.window.visibleTextEditors.find((e) => e.document.uri.fsPath === uri.fsPath);
    try {
      await vscode.window.showTextDocument(uri, {
        viewColumn: shown?.viewColumn,
        selection: new vscode.Range(start, start),
        preserveFocus: true, // so that a double click still reaches the graph
      });
    } catch {
      this.note(`${place.path} cannot be opened.`);
    } finally {
      this.isOpening = false;
    }
  }

  /** @param {string} text */
  note(text) {
    this.post({ type: 'note', text });
  }

  /** @param {object} message */
  post(message) {
    this.view?.webview.postMessage(message);
  }
}

/** The LookML file and line that the user is on. */
function cursor() {
  const editor = vscode.window.activeTextEditor;
  if (editor?.document.uri.scheme !== 'file' || !/\.(lkml|dashboard\.lookml)$/.test(editor.document.fileName)) {
    return null;
  }
  const line = editor.selection.active.line + 1;
  const { fsPath } = editor.document.uri;
  return { path: fsPath, line, key: `${fsPath}:${line}`, isDirty: editor.document.isDirty };
}

/** @param {string} id `model:sales.view:orders` is in `sales` */
function modelOf(id) {
  return id.split('.', 1)[0].replace('model:', '');
}

/** @param {string} id only a model has an id of one part */
function levelOf(id) {
  return id.startsWith('model:') && !id.includes('.') ? 'model' : 'other';
}

/** @param {vscode.Webview} webview @param {vscode.Uri} media */
function page(webview, media) {
  const nonce = crypto.randomBytes(16).toString('hex');
  const at = (/** @type {string} */ name) => webview.asWebviewUri(vscode.Uri.joinPath(media, name));
  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy"
  content="default-src 'none'; style-src ${webview.cspSource}; script-src 'nonce-${nonce}'">
<link rel="stylesheet" href="${at('view.css')}">
</head>
<body>
<header>
<nav id="tabs"></nav>
<div id="search"><input id="query" type="text" placeholder="Search a view or field" aria-label="Search a view or field" spellcheck="false" autocomplete="off"><div id="hits" hidden></div></div>
</header>
<div id="toolbar" hidden></div>
<main><svg id="graph" role="img" aria-label="Lineage"></svg><aside id="legend" hidden></aside><p id="message"></p></main>
<footer id="notes"></footer>
<script nonce="${nonce}" src="${at('layout.js')}"></script>
<script nonce="${nonce}" src="${at('view.js')}"></script>
</body>
</html>`;
}

module.exports = { activate };
