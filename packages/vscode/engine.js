// @ts-check
'use strict';

// Starts `lkml-graph serve --stdio` and asks it questions (docs/designs/lineage.md)

const { spawn } = require('child_process');
const os = require('os');
const path = require('path');

const PROTOCOL = 1;
const UNKNOWN_METHOD = -32601;

/** A problem that is shown to the user as it is. */
class EngineError extends Error {
  /** @param {string} message @param {'install' | 'update' | 'restart' | null} action */
  constructor(message, action = null) {
    super(message);
    this.action = action;
  }
}

class Engine {
  /** @param {string} configured the setting, or '' @param {(text: string) => void} log */
  constructor(configured, log) {
    // uv installs into this folder, which is not always on the PATH that VS Code sees
    const installed = path.join(os.homedir(), '.local', 'bin', 'lkml-graph');
    this.programs = configured ? [configured] : ['lkml-graph', installed];
    this.log = log;
    /** @type {Promise<void> | null} */
    this.started = null;
    /** @type {import('child_process').ChildProcessWithoutNullStreams | null} */
    this.process = null;
    this.isReady = false;
    /** @type {Map<number, {resolve: (value: any) => void, reject: (error: Error) => void}>} */
    this.waiting = new Map();
    this.next = 1;
    this.input = Buffer.alloc(0);
  }

  /** @param {string} method @param {object} params @returns {Promise<any>} */
  async ask(method, params) {
    if (!this.started) this.started = this.start();
    await this.started;
    return this.send(method, params);
  }

  /** @param {string} method */
  tell(method) {
    // Before the start there is nothing in memory that could be outdated
    if (this.process) this.write({ jsonrpc: '2.0', method });
  }

  stop() {
    if (this.process) this.process.kill();
  }

  async start() {
    let problem = null;
    for (const program of this.programs) {
      try {
        if (!(await this.spawn(program))) continue;
        await this.send('initialize', { protocol: PROTOCOL });
        this.isReady = true;
        return;
      } catch (error) {
        // An old or broken copy can be on the PATH, for example in a Python environment
        problem ??= error;
        this.log(`${program} does not work: ${error.message}`);
        this.stop();
        this.process = null;
      }
    }
    throw problem ?? new EngineError('The program lkml-graph was not found on this computer.', 'install');
  }

  /** @param {string} program @returns {Promise<boolean>} false when the program does not exist */
  spawn(program) {
    return new Promise((resolve, reject) => {
      // Not in the folder of the project: Windows would also look for the program there
      const child = spawn(program, ['serve', '--stdio'], { cwd: os.homedir(), windowsHide: true });
      let errors = '';
      child.on('spawn', () => {
        this.process = child;
        this.input = Buffer.alloc(0);
        this.log(`Started ${program}`);
        resolve(true);
      });
      child.on('error', (/** @type {NodeJS.ErrnoException} */ error) => {
        if (error.code === 'ENOENT') resolve(false);
        else reject(new EngineError(`${program} cannot be started: ${error.message}`, 'restart'));
      });
      child.stderr.on('data', (data) => {
        errors += data;
        this.log(String(data).trimEnd());
      });
      child.stdin.on('error', () => {}); // the program ended, which 'close' reports
      child.stdout.on('data', (data) => this.read(data));
      child.on('close', (code) => {
        if (this.process !== child) return;
        this.process = null;
        const error =
          code === 2 && errors.includes('usage:')
            ? tooOld()
            : new EngineError(stopped(program, code, errors), 'restart');
        if (this.isReady) {
          this.started = Promise.reject(error);
          this.started.catch(() => {}); // it is reported with the next question
        }
        for (const { reject } of this.waiting.values()) reject(error);
        this.waiting.clear();
      });
    });
  }

  /** @param {string} method @param {object} params @returns {Promise<any>} */
  send(method, params) {
    return new Promise((resolve, reject) => {
      const id = this.next++;
      this.waiting.set(id, { resolve, reject });
      this.write({ jsonrpc: '2.0', id, method, params });
    });
  }

  /** @param {object} message */
  write(message) {
    const body = Buffer.from(JSON.stringify(message));
    this.process?.stdin.write(`Content-Length: ${body.length}\r\n\r\n`);
    this.process?.stdin.write(body);
  }

  /** @param {Buffer} data */
  read(data) {
    this.input = Buffer.concat([this.input, data]);
    for (;;) {
      const end = this.input.indexOf('\r\n\r\n');
      if (end < 0) return;
      const size = Number(/content-length: *(\d+)/i.exec(this.input.toString('ascii', 0, end))?.[1]);
      const start = end + 4;
      if (this.input.length < start + size) return;
      const message = JSON.parse(this.input.toString('utf8', start, start + size));
      this.input = this.input.subarray(start + size);
      const question = this.waiting.get(message.id);
      this.waiting.delete(message.id);
      if (message.error?.code === UNKNOWN_METHOD) question?.reject(tooOld());
      else if (message.error) question?.reject(new EngineError(message.error.message));
      else question?.resolve(message.result);
    }
  }
}

function tooOld() {
  return new EngineError('This version of lkml-graph is too old for the extension.', 'update');
}

/** @param {string} program @param {number | null} code @param {string} errors */
function stopped(program, code, errors) {
  const reason = errors.trim().split('\n').pop();
  return `${program} stopped${code === null ? '' : ` (exit code ${code})`}${reason ? `: ${reason}` : '.'}`;
}

module.exports = { Engine, EngineError };
