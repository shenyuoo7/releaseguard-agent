const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { execFileSync } = require('node:child_process');

// Lazy import keeps failures attributable to the operation under test.
const run = (...args) => require('../review-bash.cjs').reviewBash(...args);

async function fixture(t) {
  const parent = await fs.mkdtemp(path.join(os.tmpdir(), 'releaseguard-bash-'));
  t.after(() => fs.rm(parent, { recursive: true, force: true, maxRetries: 3 }));
  const root = path.join(parent, '中文 工作区');
  await fs.mkdir(root);
  return { root, parent };
}

test('lists and searches untracked files and numbers the requested read window', async (t) => {
  const { root } = await fixture(t);
  const name = '源 代码.txt';
  await fs.writeFile(path.join(root, name), 'first\nneedle $HOME && touch marker\nthird\n');
  await fs.writeFile(path.join(root, '.env'), 'needle private information\n');
  await fs.writeFile(path.join(root, 'account.key'), 'needle private information\n');
  await fs.writeFile(path.join(root, '.env.example'), 'DEMO=value\n');
  const listing = await run(root, { action: 'list' });
  assert.equal(listing.exitCode, 0);
  assert.equal(listing.cwd, root);
  assert.match(listing.command, /bash/i);
  assert.match(listing.stdout, /源 代码.txt/);
  assert.match(listing.stdout, /\.env\.example/);
  assert.doesNotMatch(listing.stdout, /account\.key|\.env$/m);
  const read = await run(root, { action: 'read', path: name, start: 2, limit: 1 });
  assert.match(read.stdout, /源 代码.txt:2:needle \$HOME && touch marker/);
  assert.doesNotMatch(read.stdout, /first|third/);
  const found = await run(root, { action: 'search', query: '$HOME && touch marker' });
  assert.equal(found.exitCode, 0);
  assert.match(found.stdout, /源 代码.txt:2:needle/);
  assert.doesNotMatch(found.stdout, /private information/);
  await assert.rejects(fs.stat(path.join(root, 'marker')), { code: 'ENOENT' });
  const missing = await run(root, { action: 'search', query: 'unfindable' });
  assert.equal(missing.exitCode, 1);
  assert.equal(missing.stderr, '');
});

test('refuses traversal, private files and linked directories including a Windows junction', async (t) => {
  const { root, parent } = await fixture(t);
  const outside = path.join(parent, 'outside');
  await fs.mkdir(outside);
  await fs.writeFile(path.join(outside, 'confidential.txt'), 'hiddenMarker');
  await fs.symlink(outside, path.join(root, 'linked'), process.platform === 'win32' ? 'junction' : 'dir');
  for (const name of ['../outside/confidential.txt', outside, '.git/config', 'linked/confidential.txt', '.env.local', 'id_rsa', 'a:stream']) {
    await assert.rejects(run(root, { action: 'read', path: name }));
  }
  const result = await run(root, { action: 'search', query: 'hiddenMarker' });
  assert.equal(result.exitCode, 1);
  assert.equal(result.stdout, '');
});

test('redacts source credentials and bounds long output and match counts', async (t) => {
  const { root } = await fixture(t);
  const source = 'password = "secret fixture value"\n-----BEGIN PRIVATE KEY-----\nsecret-pem-line\n-----END PRIVATE KEY-----\n';
  await fs.writeFile(path.join(root, 'src.txt'), source + 'match '.repeat(18000) + '\nmatch two\n');
  const sliced = await run(root, { action: 'read', path: 'src.txt', start: 3, limit: 1 });
  assert.doesNotMatch(sliced.stdout, /secret-pem-line/);
  const result = await run(root, { action: 'read', path: 'src.txt' });
  assert.doesNotMatch(result.stdout, /secret fixture value|secret-pem-line/);
  assert.ok(Buffer.byteLength(result.stdout) <= 24576);
  assert.equal(result.truncated, true);
  const limited = await run(root, { action: 'search', query: 'match', limit: 1 });
  assert.equal(limited.truncated, true);
  assert.doesNotMatch(limited.stdout, /match two/);
});

test('reviews working and committed Git changes, neglects private paths and leaves the index untouched', async (t) => {
  const { root } = await fixture(t);
  const git = (...args) => execFileSync('git', ['-c', 'user.name=Tester', '-c', 'user.email=test@example.com', '-c', 'commit.gpgsign=false', ...args], { cwd: root, encoding: 'utf8' }).trim();
  git('init', '-q');
  await fs.writeFile(path.join(root, '版本.txt'), 'first\n');
  await fs.writeFile(path.join(root, '.env'), 'private-before\n');
  git('add', '.');
  git('commit', '-qm', 'first version');
  await fs.writeFile(path.join(root, '版本.txt'), 'second\n');
  await fs.writeFile(path.join(root, '.env'), 'private-after\n');
  git('add', '.');
  git('commit', '-qm', 'second version');
  await fs.writeFile(path.join(root, '版本.txt'), 'working\n');
  await fs.writeFile(path.join(root, 'untracked.txt'), 'new\n');
  const index = path.join(root, '.git', 'index');
  const before = (await fs.stat(index)).mtimeMs;
  const changes = await run(root, { action: 'status' });
  assert.equal(changes.exitCode, 0, changes.stderr);
  assert.match(changes.stdout, /版本.txt/);
  assert.match(changes.stdout, /\?\? untracked.txt/);
  const working = await run(root, { action: 'diff' });
  assert.match(working.stdout, /\+working/);
  const compared = await run(root, { action: 'diff', base: 'HEAD~1', head: 'HEAD' });
  assert.match(compared.stdout, /\+second/);
  assert.doesNotMatch(compared.stdout, /private-(before|after)|\.env/);
  const log = await run(root, { action: 'log', limit: 1 });
  assert.match(log.stdout, /second version/);
  assert.doesNotMatch(log.stdout, /first version/);
  assert.equal((await fs.stat(index)).mtimeMs, before);
  await assert.rejects(run(root, { action: 'diff', base: '--output=marker' }));
});

test('rejects unsupported operations, cancellation and invalid inputs', async (t) => {
  const { root } = await fixture(t);
  for (const args of [{ action: 'exec' }, { action: 'list', command: 'anything' }, { action: 'read' }, { action: 'search', query: '' }, { action: 'list', limit: -1 }]) {
    await assert.rejects(run(root, args));
  }
  await assert.rejects(run(root, { action: 'list' }, AbortSignal.abort()), { name: 'AbortError' });
});

test('discloses the search command and scope, skips tool caches and redacts search credentials', async (t) => {
  const { root } = await fixture(t);
  await fs.mkdir(path.join(root, '.mypy_cache'));
  await fs.writeFile(path.join(root, '.mypy_cache', 'cache.db'), 'needle');
  await fs.mkdir(path.join(root, 'src'));
  await fs.writeFile(path.join(root, 'src', 'index.txt'), 'needle');
  const result = await run(root, { action: 'search', path: 'src', query: 'needle' });
  assert.match(result.command, /awk/);
  assert.match(result.command, /src/);
  assert.match(result.command, /needle/);
  const secret = await run(root, { action: 'search', query: 'password=secret-fixture' });
  assert.doesNotMatch(secret.command, /secret-fixture/);
  assert.doesNotMatch((await run(root, { action: 'search', query: 'needle' })).stdout, /cache\.db/);
});

test('aborting a running Bash command waits for its process to exit', async (t) => {
  const { root } = await fixture(t);
  const bus = require('node:diagnostics_channel').channel('child_process');
  const controller = new AbortController();
  let pid;
  const observe = ({ process: child }) => child.once('spawn', () => {
    if (!/[/\\]bash(?:\.exe)?$/.test(child.spawnfile)) return;
    pid = child.pid;
    controller.abort();
  });
  bus.subscribe(observe);
  t.after(() => bus.unsubscribe(observe));
  await assert.rejects(run(root, { action: 'list' }, controller.signal), { name: 'AbortError' });
  assert.ok(pid);
  assert.throws(() => process.kill(pid, 0), { code: 'ESRCH' });
});

test('diff in a repository before its first commit shows staged and subsequent working changes', async (t) => {
  const { root } = await fixture(t);
  execFileSync('git', ['init', '-q'], { cwd: root });
  await fs.writeFile(path.join(root, 'first.txt'), 'initial');
  execFileSync('git', ['add', 'first.txt'], { cwd: root });
  await fs.writeFile(path.join(root, 'first.txt'), 'working copy');
  const result = await run(root, { action: 'diff' });
  assert.equal(result.exitCode, 0, result.stderr);
  assert.match(result.stdout, /\+working copy/);
});

test('Git worktree filters are disabled and repository pointer files cannot select a different project', async (t) => {
  const { root, parent } = await fixture(t);
  const git = (...args) => execFileSync('git', args, { cwd: root, encoding: 'utf8' });
  git('init', '-q');
  await fs.writeFile(path.join(root, '.gitattributes'), '*.txt filter=fixture');
  await fs.writeFile(path.join(root, 'src.txt'), 'old');
  git('add', '.');
  git('-c', 'user.name=Fixture', '-c', 'user.email=test@example.com', '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture');
  git('config', 'filter.fixture.clean', 'absent-releaseguard-fixture-helper');
  git('config', 'filter.fixture.required', 'true');
  await fs.writeFile(path.join(root, 'src.txt'), 'updated');
  const result = await run(root, { action: 'diff' });
  assert.equal(result.exitCode, 0, result.stderr);
  assert.match(result.stdout, /\+updated/);
  const other = path.join(parent, 'other');
  await fs.mkdir(other);
  await fs.writeFile(path.join(other, '.git'), 'gitdir: ' + path.join(root, '.git') + '\n');
  await assert.rejects(run(other, { action: 'log' }));
});
