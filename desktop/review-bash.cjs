const fs = require('node:fs/promises');
const { constants, existsSync } = require('node:fs');
const path = require('node:path');
const { spawn } = require('node:child_process');
const { stripVTControlCharacters } = require('node:util');
const { Readable } = require('node:stream');
const { pipeline } = require('node:stream/promises');

const OUTPUT_BYTES = 24 * 1024;
const FILE_BYTES = 2 * 1024 * 1024;
const SEARCH_BYTES = 24 * 1024 * 1024;
const MAX_ENTRIES = 10000;
const windows = process.platform === 'win32';
const controls = /[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/;
const excluded = /^(?:\.git|\.ssh|\.aws|\.kube|\.gnupg|\.runtime|node_modules|\.venv|__pycache__|\.npmrc|\.pypirc|\.netrc|\.git-credentials|\.env(?:\..*)?|.*\.(?:pem|key|pfx|p12|jks|keystore)|id_(?:rsa|dsa|ecdsa|ed25519).*|credentials(?:[._-].*)?|secrets?(?:[._-].*)?)$/i;
const caches = new Set(['.mypy_cache', '.pytest_cache', '.ruff_cache', '.tox', '.nox', '.cache']);
const blockedPart = (name) => !name || name === '.' || name === '..' || controls.test(name) || caches.has(name.toLowerCase()) ||
  /[\\:]/.test(name) || /[. ]$/.test(name) || /^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(name) ||
  (excluded.test(name) && !/^\.env\.(?:example|sample|template)$/i.test(name));

const supported = {
  list: ['path', 'limit'], read: ['path', 'start', 'limit'], search: ['path', 'query', 'limit'],
  status: ['path', 'limit'], diff: ['path', 'base', 'head', 'limit'], log: ['path', 'base', 'head', 'limit'],
};

function validate(args) {
  if (!args || typeof args !== 'object' || typeof args.action !== 'string' || !Object.hasOwn(supported, args.action) ||
      Object.keys(args).some(key => key !== 'action' && !supported[args.action].includes(key))) {
    throw new Error('不支持的 Bash 审查操作或参数。');
  }
  if (args.path !== undefined && (typeof args.path !== 'string' || args.path.length > 1024 ||
      (args.path !== '.' && args.path.split('/').some(blockedPart)))) throw new Error('只允许工作区内可审查的相对路径。');
  if (args.action === 'read' && (!args.path || args.path === '.')) throw new Error('读取操作需要文件路径。');
  if (args.action === 'search' && (typeof args.query !== 'string' || !args.query.trim() ||
      args.query.length > 240 || controls.test(args.query))) throw new Error('搜索词须为 1 至 240 个字符的单行文字。');
  for (const [key, max] of [['start', 1000000], ['limit', 200]]) {
    if (args[key] !== undefined && (!Number.isInteger(args[key]) || args[key] < 1 || args[key] > max)) throw new Error('行号或数量超出范围。');
  }
  for (const ref of [args.base, args.head]) {
    if (ref !== undefined && (typeof ref !== 'string' || ref.length > 200 || ref.includes('..') ||
        !/^[\w][\w.+/-]*(?:[~^]\d*)*$/.test(ref))) throw new Error('无效的 Git 引用。');
  }
}

function safeText(text) {
  return stripVTControlCharacters(text).replace(/\r\n/g, '\n').replace(/[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/g, '')
    .replace(/-----BEGIN [^-\n]*PRIVATE KEY-----[\s\S]*?(?:-----END [^-\n]*PRIVATE KEY-----|$)/gi,
      block => block.split('\n').map(() => '[REDACTED]').join('\n'))
    .replace(/(\b[\w-]*(?:api[_-]?key|password|passwd|secret|token|authorization)["']?\s*[:=][ \t]*)(?:"[^"\n]*"?|'[^'\n]*'?|(?:bearer[ \t]+)?[^\s;,]+)/gi, '$1[REDACTED]')
    .replace(/\bbearer[ \t]+[^\s"']+|\b(?:gh[pousr]_|github_pat_|sk-)[\w-]{8,}|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\beyJ[\w-]+\.[\w-]+\.[\w-]+|[a-z][a-z\d+.-]*:\/\/[^\s/:@]+:[^\s/@]+@|[A-Za-z\d+/]{60,}={0,2}/gi, '[REDACTED]');
}

function within(root, target) {
  const relative = path.relative(root, target);
  return relative !== '..' && !relative.startsWith('..' + path.sep) && !path.isAbsolute(relative);
}

async function checkedPath(root, rel, missing = false) {
  let target = root;
  if (rel && rel !== '.') {
    for (const part of rel.split('/')) {
      if (blockedPart(part)) throw new Error('路径包含受保护的文件或目录。');
      target = path.join(target, part);
      let info;
      try { info = await fs.lstat(target); }
      catch (error) { if (missing && error.code === 'ENOENT') return null; throw error; }
      if (info.isSymbolicLink() || (!info.isDirectory() && (!info.isFile() || info.nlink !== 1))) {
        throw new Error('不读取链接或特殊文件。');
      }
    }
  }
  if (path.relative(target, await fs.realpath(target)) !== '') throw new Error('路径不能经过重定向。');
  return target;
}

async function sourceFile(root, rel) {
  const target = await checkedPath(root, rel);
  const file = await fs.open(target, constants.O_RDONLY | (constants.O_NOFOLLOW || 0));
  try {
    const stat = await file.stat({ bigint: true });
    const current = await fs.lstat(await checkedPath(root, rel), { bigint: true });
    if (!stat.isFile() || stat.nlink !== 1n || stat.dev !== current.dev || stat.ino !== current.ino) throw new Error('文件已变化。');
    const size = Math.min(Number(stat.size), FILE_BYTES);
    const bytes = Buffer.alloc(size);
    let offset = 0;
    while (offset < size) {
      const { bytesRead } = await file.read(bytes, offset, offset ? size - offset : Math.min(size, 8192), offset);
      if (!bytesRead) break;
      offset += bytesRead;
      if (offset <= 8192 && bytes.subarray(0, offset).includes(0)) return { binary: true, size: offset, capped: false };
    }
    const capped = stat.size > BigInt(FILE_BYTES);
    let content = bytes.subarray(0, offset);
    if (capped) content = content.subarray(0, content.lastIndexOf(10) + 1);
    if (content.includes(0)) return { binary: true, size, capped };
    let text;
    try { text = new TextDecoder('utf-8', { fatal: true }).decode(content); }
    catch { return { binary: true, size, capped }; }
    return { text: safeText(text), size, capped };
  } finally { await file.close(); }
}

function binaries(root) {
  if (!windows) return { bash: '/bin/bash', git: '/usr/bin/git', path: '/usr/bin:/bin' };
  const installs = [
    process.env.ProgramFiles && path.join(process.env.ProgramFiles, 'Git'),
    process.env.LOCALAPPDATA && path.join(process.env.LOCALAPPDATA, 'Programs', 'Git'),
  ];
  for (const entry of (process.env.PATH || '').split(';')) {
    if (!path.isAbsolute(entry)) continue;
    if (/[/\\](?:bin|cmd)$/i.test(entry)) installs.push(path.dirname(entry));
    if (/[/\\]mingw(?:64|32)[/\\]bin$/i.test(entry)) installs.push(path.dirname(path.dirname(entry)));
  }
  for (const install of installs.filter(Boolean)) {
    if (within(root, install)) continue;
    const bash = path.join(install, 'usr', 'bin', 'bash.exe');
    const git = path.join(install, 'mingw64', 'bin', 'git.exe');
    if (existsSync(bash) && existsSync(git)) return { bash, git: git.replaceAll('\\', '/'), path: '/usr/bin:/mingw64/bin' };
  }
  throw new Error('未找到 Git Bash。请安装 Git for Windows 并将 Git 的 cmd 目录加入 PATH。');
}

function terminate(child) {
  if (!child.pid) return;
  if (windows) {
    const killer = spawn(path.join(process.env.SystemRoot, 'System32', 'taskkill.exe'), ['/pid', String(child.pid), '/t', '/f'],
      { env: { SystemRoot: process.env.SystemRoot }, windowsHide: true, stdio: 'ignore' });
    killer.once('error', () => child.kill());
    killer.once('exit', code => { if (code) child.kill(); });
  } else {
    try { process.kill(-child.pid, 'SIGKILL'); } catch { child.kill('SIGKILL'); }
  }
}

// Only this constant shell program is evaluated. Executables, filters and Git
// options come from the application. MSYS expands unquoted wildcard-looking
// native command-line arguments even before Bash starts; importing argument
// values through individually quoted environment expansions preserves them.
function shellWord(value) {
  const safe = safeText(String(value));
  return /^[\w./~^:=+-]+$/.test(safe) ? safe : "'" + safe.replaceAll("'", "'\\''") + "'";
}

function bash(context, argv, { input = '', env = {}, cap = OUTPUT_BYTES + 4096, display = argv } = {}) {
  const { root, bin, signal } = context;
  signal.throwIfAborted();
  if (context.commands.join('\n').length < 2800) context.commands.push(display.map(shellWord).join(' ').slice(0, 3000));
  return new Promise((resolve, reject) => {
    const bindings = Object.fromEntries(argv.map((arg, i) => ['RG_ARG_' + i, arg]));
    const script = 'exec ' + Object.keys(bindings).map(key => '"$' + key + '"').join(' ');
    const child = spawn(bin.bash, ['--noprofile', '--norc', '-c', script], {
      cwd: root, windowsHide: true, detached: !windows,
      env: {
        ...(windows ? { SystemRoot: process.env.SystemRoot, NoDefaultCurrentDirectoryInExePath: '1', MSYS2_ARG_CONV_EXCL: '*' } : {}),
        PATH: bin.path, HOME: '/dev/null', LC_ALL: 'C', TERM: 'dumb', HISTFILE: '/dev/null',
        GIT_CONFIG_NOSYSTEM: '1', GIT_CONFIG_GLOBAL: windows ? 'NUL' : '/dev/null',
        GIT_ATTR_NOSYSTEM: '1', GIT_OPTIONAL_LOCKS: '0', GIT_TERMINAL_PROMPT: '0',
        GIT_NO_LAZY_FETCH: '1', GIT_ALLOW_PROTOCOL: '', GIT_NO_REPLACE_OBJECTS: '1',
        ...env, ...bindings,
      },
    });
    const streams = { stdout: [], stderr: [] };
    let total = 0, capped = false, stopping = false;
    const stop = () => { if (!stopping) { stopping = true; terminate(child); } };
    signal.addEventListener('abort', stop, { once: true });
    for (const key of Object.keys(streams)) {
      child[key].on('data', chunk => {
        const free = cap - total;
        if (free > 0) {
          const part = chunk.subarray(0, free);
          streams[key].push(part);
          total += part.length;
        }
        if (chunk.length > free) { capped = true; stop(); }
      });
    }
    let writing;
    let inputError;
    if (typeof input?.[Symbol.asyncIterator] === 'function') {
      writing = pipeline(Readable.from(input), child.stdin).catch(error => {
        if (!['EPIPE', 'ECONNRESET', 'EOF', 'ERR_STREAM_PREMATURE_CLOSE'].includes(error.code)) { inputError = error; stop(); }
      });
    } else {
      child.stdin.on('error', error => { if (!['EPIPE', 'ECONNRESET', 'EOF'].includes(error.code)) stop(); });
      child.stdin.end(input);
    }
    child.once('error', error => { signal.removeEventListener('abort', stop); reject(error); });
    child.once('close', async code => {
      signal.removeEventListener('abort', stop);
      await writing;
      if (signal.aborted) return reject(signal.reason);
      if (inputError) return reject(inputError);
      resolve({ stdout: Buffer.concat(streams.stdout).toString(), stderr: Buffer.concat(streams.stderr).toString(), exitCode: capped ? 0 : code ?? 2, truncated: capped });
    });
  });
}

async function* files(root, rel, state, signal) {
  signal.throwIfAborted();
  const target = await checkedPath(root, rel);
  if ((await fs.lstat(target)).isFile()) { yield rel; return; }
  const dir = await fs.opendir(target);
  for await (const entry of dir) {
    signal.throwIfAborted();
    if (++state.entries > MAX_ENTRIES) { state.truncated = true; return; }
    if (blockedPart(entry.name) || entry.isSymbolicLink() || !(entry.isFile() || entry.isDirectory())) continue;
    const child = rel === '.' ? entry.name : rel + '/' + entry.name;
    // Ignore entries that disappeared, links and unreadable subtrees during a walk.
    try { yield* files(root, child, state, signal); }
    catch (error) { signal.throwIfAborted(); if (!['ENOENT', 'EACCES', 'EPERM'].includes(error.code) && !/链接|重定向/.test(error.message)) throw error; }
    if (state.entries > MAX_ENTRIES) return;
  }
}

async function local(context, args, limit) {
  const { root, signal } = context;
  const env = { RG_START: String(args.start || 1), RG_LIMIT: String(limit + 1), RG_PATH: args.path || '.', RG_QUERY: args.query || '' };
  context.commands.push('# 输入取自已校验的工作区路径 ' + shellWord(env.RG_PATH));
  if (args.action !== 'list') {
    const keys = args.action === 'read' ? ['RG_PATH','RG_START','RG_LIMIT'] : ['RG_QUERY','RG_LIMIT'];
    context.commands.push('export ' + keys.map(key => key + '=' + shellWord(env[key])).join(' '));
  }
  if (args.action === 'read') {
    const file = await sourceFile(root, args.path);
    if (file.binary) throw new Error('只支持读取 UTF-8 文本。');
    const result = await bash(context, ['/usr/bin/awk', 'NR >= ENVIRON["RG_START"] { print ENVIRON["RG_PATH"] ":" NR ":" $0; if (++n >= ENVIRON["RG_LIMIT"]) exit }'], { input: file.text, env });
    result.truncated ||= file.capped;
    return result;
  }
  const state = { entries: 0, truncated: false };
  async function* input() {
    let size = 0, count = 0;
    for await (const name of files(root, args.path || '.', state, signal)) {
      if (args.action === 'list') {
        yield name + '\n';
        if (++count > limit) break;
      } else {
        const file = await sourceFile(root, name);
        size += file.size;
        if (size > SEARCH_BYTES) { state.truncated = true; break; }
        if (file.binary) continue;
        state.truncated ||= file.capped;
        yield '\x1e' + name + '\n' + file.text + (file.text.endsWith('\n') || !file.text ? '' : '\n');
      }
    }
  }
  // U+001E is reserved for path records. Both path validation and source
  // sanitization remove it from repository data before that data enters awk.
  const program = args.action === 'list'
    ? ['/usr/bin/cat']
    : ['/usr/bin/awk', '/^\\036/ { file=substr($0,2); n=0; next } { n++; if (index($0,ENVIRON["RG_QUERY"])) { print file ":" n ":" $0; if (++hits >= ENVIRON["RG_LIMIT"]) exit } } END { if (!hits) exit 1 }'];
  const result = await bash(context, program, { input: input(), env });
  result.truncated ||= state.truncated;
  return result;
}

async function controlText(file) {
  const info = await fs.lstat(file);
  if (!info.isFile() || info.size > 8192 || path.relative(file, await fs.realpath(file))) throw new Error('Git 元数据指针无效。');
  return (await fs.readFile(file, 'utf8')).trimEnd();
}

// A genuine linked worktree points back to the selected directory. Plain .git
// redirect files must never let a project choose another repository to inspect.
async function metadata(root) {
  const dot = path.join(root, '.git');
  const info = await fs.lstat(dot);
  if (info.isSymbolicLink()) throw new Error('Git 元数据目录不能是链接。');
  let work = dot, common = dot;
  if (info.isFile() && info.size < 8192) {
    const match = /^gitdir: ([^\r\n]+)$/.exec(await controlText(dot));
    if (!match) throw new Error('无效的 Git 工作树。');
    work = await fs.realpath(path.resolve(root, match[1]));
    if (path.basename(path.dirname(work)) !== 'worktrees') throw new Error('不支持此 Git 目录重定向。');
    const backlink = await controlText(path.join(work, 'gitdir'));
    const shared = await controlText(path.join(work, 'commondir'));
    common = path.dirname(path.dirname(work));
    if (path.relative(dot, await fs.realpath(path.resolve(work, backlink))) || path.relative(common, path.resolve(work, shared))) {
      throw new Error('Git 工作树与所选目录不匹配。');
    }
  } else if (!info.isDirectory() || existsSync(path.join(dot, 'commondir'))) {
    throw new Error('请选择 Git 工作树根目录。');
  }
  for (const target of [path.join(work, 'HEAD'), path.join(work, 'index'), ...['objects', 'objects/pack', 'objects/info', 'refs', 'info', 'packed-refs', 'shallow'].map(key => path.join(common, key))]) {
    if (existsSync(target) && path.relative(target, await fs.realpath(target))) throw new Error('Git 元数据不能经过重定向。');
  }
  return { work, common };
}

async function gitCommand(context) {
  const { root, bin } = context;
  const { work, common } = await metadata(root);
  const options = ['--no-pager', '--no-optional-locks', '--no-replace-objects', '--literal-pathspecs',
    '--git-dir=' + work.replaceAll('\\', '/'), '--work-tree=.',
    '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null', '-c', 'core.quotePath=false',
    '-c', 'core.attributesFile=/dev/null', '-c', 'core.excludesFile=/dev/null', '-c', 'color.ui=false',
    '-c', 'core.untrackedCache=false', '-c', 'core.preloadIndex=false', '-c', 'credential.helper=',
    '-c', 'maintenance.auto=false', '-c', 'gc.auto=0', '-c', 'diff.submodule=short'];
  // Reading names from stdin prevents Git from honoring include paths while
  // examining config. Reject unfamiliar settings before entering the repository.
  const safeKey = /^(?:core\.(?:repositoryformatversion|filemode|bare|logallrefupdates|symlinks|ignorecase|autocrlf|eol|safecrlf|precomposeunicode|protectntfs|protecthfs|fscache|longpaths|fsmonitor|hookspath|quotepath|attributesfile|excludesfile|untrackedcache|preloadindex)|extensions\.(?:worktreeconfig|objectformat)|remote\..+\.(?:url|pushurl|fetch|push|tagopt)|branch\..+\.(?:remote|merge|pushremote|rebase|description)|user\.(?:name|email|signingkey)|credential(?:\..+)?\.(?:username|helper|usehttppath)|init\.defaultbranch|commit\.gpgsign|diff\.external|diff\.[\w.-]+\.(?:command|textconv)|color\.ui)$/i;
  for (const config of [path.join(common, 'config'), path.join(work, 'config.worktree')]) {
    if (!existsSync(config)) continue;
    const stat = await fs.lstat(config);
    if (!stat.isFile() || stat.isSymbolicLink() || stat.size > 256 * 1024 || path.relative(config, await fs.realpath(config))) throw new Error('不支持此 Git 配置文件。');
    const parsed = await bash(context, [bin.git, 'config', '--no-includes', '--file', '-', '--null', '--name-only', '--list'],
      { input: await fs.readFile(config), env: { GIT_DIR: windows ? 'NUL' : '/dev/null' }, cap: 256 * 1024,
        display: ['git', 'config', '--no-includes', '--file', '-', '--null', '--name-only', '--list'] });
    if (parsed.exitCode || parsed.truncated) throw new Error('无法验证本地 Git 配置。');
    for (const key of parsed.stdout.split('\0').filter(Boolean)) {
      if (safeKey.test(key)) continue;
      if (/^filter\.[\w.-]+\.(clean|smudge|process|required)$/i.test(key)) {
        options.push('-c', key + (/\.required$/i.test(key) ? '=false' : '='));
      } else throw new Error('本地 Git 配置包含审查工具未支持的设置。');
    }
  }
  for (const file of ['alternates', 'http-alternates']) {
    if (existsSync(path.join(common, 'objects', 'info', file))) throw new Error('不支持链接到其他对象库的 Git 项目。');
  }
  context.commands.push('# 以下 Git 命令使用固定只读选项');
  return (args, optionsForOutput) => bash(context, [bin.git, ...options, ...args], { ...optionsForOutput, display: ['git', ...args] });
}

async function gitReview(context, args, limit) {
  const { root } = context;
  const git = await gitCommand(context);
  const rel = args.path || '.';
  await checkedPath(root, rel, true);
  if (args.action === 'log') {
    const rev = args.base ? args.base + '..' + (args.head || 'HEAD') : args.head || 'HEAD';
    return git(['log', '--no-patch', '--no-decorate', '--no-show-signature', '--format=%h %s', '-n', String(limit + 1), rev, '--', rel]);
  }
  const diffFlags = ['diff', '--no-ext-diff', '--no-textconv', '--no-renames', '--no-color', '--ignore-submodules=all', '--diff-algorithm=myers'];
  const revisions = [];
  if (args.action === 'diff') {
    for (const ref of (args.head ? [args.base || 'HEAD', args.head] : [args.base || 'HEAD'])) {
      let resolved = await git(['rev-parse', '--verify', '--quiet', '--end-of-options', ref + '^{commit}']);
      if (resolved.exitCode === 1 && !args.base && !args.head) resolved = await git(['hash-object', '-t', 'tree', '--stdin']);
      const hash = resolved.stdout.trim();
      if (resolved.exitCode || !/^(?:[\da-f]{40}|[\da-f]{64})$/.test(hash)) return { ...resolved, exitCode: 2, stdout: '', stderr: '找不到指定的本地 Git 提交。' };
      revisions.push(hash);
    }
  }
  const names = args.action === 'status'
    ? await git(['status', '--porcelain=v1', '-z', '--untracked-files=all', '--no-renames', '--ignore-submodules=all', '--', rel], { cap: 512 * 1024 })
    : await git([...diffFlags, '--name-only', '-z', ...revisions, '--', rel], { cap: 512 * 1024 });
  if (names.exitCode) return names;
  const paths = [], rows = [];
  // A capped NUL-separated list may end halfway through the final filename.
  const records = names.stdout.split('\0');
  records.pop();
  for (const record of records) {
    context.signal.throwIfAborted();
    const name = args.action === 'status' ? record.slice(3) : record;
    if (!name || name.split('/').some(blockedPart)) continue;
    try { await checkedPath(root, name, true); } catch { continue; }
    paths.push(name);
    if (args.action === 'status') {
      rows.push(record);
      if (rows.length > limit) break;
    }
  }
  if (args.action === 'status' || !paths.length) return { ...names, stdout: rows.join('\n') };
  // Paths are passed literally, in batches below Windows' command-line limit.
  let stdout = '';
  for (let i = 0; i < paths.length;) {
    const batch = [];
    let length = 0;
    while (i < paths.length && length < 7000 && batch.length < 100) { length += paths[i].length + 3; batch.push(paths[i++]); }
    const patch = await git([...diffFlags, '--unified=3', ...revisions, '--', ...batch]);
    if (patch.exitCode) return patch;
    stdout += patch.stdout;
    if (patch.truncated || Buffer.byteLength(stdout) > OUTPUT_BYTES) return { ...patch, stdout, truncated: true };
  }
  return { ...names, stdout };
}

function bounded(text, limit, max = OUTPUT_BYTES) {
  const rows = safeText(text).replace(/\n$/, '').split('\n');
  const result = [];
  let size = 0;
  for (const row of rows) {
    size += Buffer.byteLength(row) + (result.length ? 1 : 0);
    if (result.length === limit || size > max) return { text: result.join('\n'), truncated: true };
    result.push(row);
  }
  return { text: result.join('\n'), truncated: false };
}

async function reviewBash(cwd, args, signal) {
  validate(args);
  if (typeof cwd !== 'string' || !path.isAbsolute(cwd)) throw new Error('请选择有效的项目目录。');
  const timeout = AbortSignal.timeout(12000);
  const active = signal ? AbortSignal.any([signal, timeout]) : timeout;
  active.throwIfAborted();
  const root = await fs.realpath(cwd);
  if (!(await fs.stat(root)).isDirectory()) throw new Error('请选择项目目录。');
  const context = { root, signal: active, bin: binaries(root), commands: [] };
  const limit = args.limit || (args.action === 'log' ? 15 : 120);
  const isGit = ['diff', 'status', 'log'].includes(args.action);
  const result = await (isGit ? gitReview(context, args, limit) : local(context, args, limit));
  active.throwIfAborted();
  const out = bounded(result.stdout, limit), err = bounded(result.stderr, 64, OUTPUT_BYTES - Buffer.byteLength(out.text));
  return { command: 'Git Bash\n' + context.commands.join('\n'), cwd: root, exitCode: result.exitCode,
    stdout: out.text, stderr: err.text, truncated: Boolean(result.truncated || out.truncated || err.truncated) };
}

module.exports = { reviewBash };
