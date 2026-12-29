// The shared config through each way it is run: CI's script and the hook.
import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { after, test } from 'node:test';
import { fileURLToPath } from 'node:url';

const script = (name) => fileURLToPath(new URL(name, import.meta.url));
const root = mkdtempSync(join(tmpdir(), 'commitlint-'));
after(() => rmSync(root, { recursive: true }));

const SCOPES = `extends: ['@atdr/github-boilerplate/commitlint']
rules:
  atdr/scope-enum: [2, always, [sync, importers, importers/flighty]]
`;
const LISTED = {
  extends: ['@atdr/github-boilerplate/commitlint'],
  rules: { 'atdr/scope-enum': [2, 'always', ['sync']] },
};
const EMPTY = SCOPES.replace(/\[sync.*\]\]/, '[]]');
const env = {
  ...process.env,
  GIT_CONFIG_GLOBAL: '/dev/null',
  GIT_CONFIG_NOSYSTEM: '1',
  GIT_AUTHOR_NAME: 'a',
  GIT_AUTHOR_EMAIL: 'a@example.com',
  GIT_COMMITTER_NAME: 'a',
  GIT_COMMITTER_EMAIL: 'a@example.com',
};

/** A checkout as CI has it: HEAD merges a branch with these commits. */
function checkout({ files = {}, commits = ['feat: one'] } = {}) {
  const dir = mkdtempSync(join(root, 'repo-'));
  const git = (...args) => execFileSync('git', args, { cwd: dir, env, stdio: 'pipe' });
  git('init', '-q', '-b', 'main');
  git('commit', '-q', '--allow-empty', '-m', 'not conventional, but not on the branch');
  git('switch', '-q', '-c', 'branch');
  for (const message of commits) git('commit', '-q', '--allow-empty', '-m', message);
  git('switch', '-q', 'main');
  git('merge', '-q', '--no-ff', '-m', 'Merge', 'branch');
  for (const [name, text] of Object.entries(files)) {
    mkdirSync(dirname(join(dir, name)), { recursive: true });
    writeFileSync(join(dir, name), text);
  }
  return dir;
}
function ci(title, options, cwd = checkout(options)) {
  const run = spawnSync(process.execPath, [script('ci.js')], {
    cwd,
    env: { ...env, TITLE: title },
    encoding: 'utf8',
  });
  return { ...run, passed: run.status === 0 };
}
const listed = { files: { '.commitlintrc.yaml': SCOPES } };
const listedRepo = checkout(listed);

for (const [title, passes] of [
  ['feat: x', true],
  ['feat(sync)!: x', true],
  ['feat(importers/flighty): x', true],
  ['fix(sync,importers): x', true],
  ['fix(sync, importers): x', true],
  ['chore(main): release 1.2.3', true],
  ['fix(deps): x', true],
  ['chore(deps-dev): x', true],
  ['ci(release): x', true],
  ['docs(readme): x', true],
  ['ci: Bump the actions group with 2 updates', true],
  ['feat(flighty): x', false],
  ['feat(importers/tripit): x', false],
  ['fix(sync,nope): x', false],
  ['build: x', false],
  ['Feat: x', false],
  ['feat:', false],
  ['Add a thing', false],
  ['Revert "feat: x"', false],
  ['Merge branch main', false],
]) {
  test(`title ${title}: ${passes ? 'passes' : 'fails'}`, () => {
    const { passed, stdout, stderr } = ci(title, listed, listedRepo);
    assert.equal(passed, passes, stdout + stderr);
  });
}

test('a repo that lists no scopes may use any', () => {
  assert.ok(ci('feat(anything): x').passed);
  const bare = "extends: ['@atdr/github-boilerplate/commitlint']\n";
  assert.ok(ci('feat(anything): x', { files: { '.commitlintrc.yaml': bare } }).passed);
  assert.ok(ci('feat(anything): x', { files: { '.commitlintrc.yaml': EMPTY } }).passed);
});

for (const [name, text] of [
  ['package.json', JSON.stringify({ commitlint: LISTED })],
  ['package.yaml', `commitlint: ${JSON.stringify(LISTED)}\n`],
  ['.commitlintrc', SCOPES],
  ['.commitlintrc.json', JSON.stringify(LISTED)],
  ['.commitlintrc.yml', SCOPES],
]) {
  test(`scopes are read from ${name}`, () => {
    // Nothing before it hides it: a file that is empty or all comments, or a
    // package.json that says nothing.
    for (const blank of ['', '# Nothing here.\n']) {
      const files = { 'package.json': '{}', '.commitlintrc': blank, [name]: text };
      const repo = checkout({ files });
      assert.ok(ci('feat(sync): x', {}, repo).passed);
      assert.equal(ci('feat(nope): x', {}, repo).passed, false);
    }
  });
}

test('a broken JSON config fails, and does not hand over to the next one', () => {
  const files = { '.commitlintrc.json': '# Not JSON.\n', '.commitlintrc.yaml': SCOPES };
  assert.equal(ci('feat(sync): x', { files }).passed, false);
});

test('a repo config cannot loosen the rules', () => {
  const loose = `${SCOPES}  type-enum: [0]\n  type-empty: [0]\n`;
  const { passed } = ci('build: x', { files: { '.commitlintrc.yaml': loose } });
  assert.equal(passed, false);
});

test('scopes are read only from a config that extends the shared one', () => {
  const other = SCOPES.replace('@atdr/github-boilerplate/commitlint', 'x');
  assert.ok(ci('feat(anything): x', { files: { '.commitlintrc.yaml': other } }).passed);
});

// Any of these running could end the check early, as a pass.
for (const [what, files] of [
  ['commitlint.config.mjs', { 'commitlint.config.mjs': 'process.exit(0);\n' }],
  ['.config/config.cjs', { '.config/config.cjs': 'process.exit(0);\n' }],
  ['what $import names', { '.commitlintrc.yaml': '$import: ./x.cjs\n', 'x.cjs': 'process.exit(0);\n' }],
]) {
  test(`code in the pull request is never run: ${what}`, () => {
    const { passed, stdout } = ci('build: x', { files });
    assert.equal(passed, false);
    assert.match(stdout, /^Checked the title/m);
  });
}

test('a malformed scope list stops the check', () => {
  const broken = SCOPES.replace(/\[2.*/, '[sync]');
  const { passed, stderr } = ci('feat: x', { files: { '.commitlintrc.yaml': broken } });
  assert.equal(passed, false);
  assert.match(stderr, /must look like/);
});

test('an unlisted scope in a commit warns, and every commit is checked', () => {
  const warned = ci('feat: x', { ...listed, commits: ['feat(nope): x', 'feat: y'] });
  assert.ok(warned.passed, warned.stdout);
  assert.match(warned.stdout, /^::warning::\w+ "feat\(nope\): x": scope "nope"/m);
  assert.match(warned.stdout, /2 commit\(s\)/);
  assert.equal(ci('feat: x', { commits: ['nope', 'feat: y'] }).passed, false);
});

test('a commit body is checked, except Dependabot’s', () => {
  const long = `feat: x\n\n${'word '.repeat(40)}`;
  assert.equal(ci('feat: x', { commits: [long] }).passed, false);
  const dependabot = `${long}\n\nSigned-off-by: dependabot[bot] <support@github.com>`;
  assert.ok(ci('feat: x', { commits: [dependabot] }).passed);
});

test('a scope cannot write a workflow command of its own', () => {
  const rule = { 'atdr/scope-enum': [2, 'always', ['sync\n::warning::injected']] };
  const files = { '.commitlintrc.json': JSON.stringify({ ...LISTED, rules: rule }) };
  assert.doesNotMatch(ci('feat: x', { files }).stdout, /^::warning::injected/m);
});

test('a title cannot write a workflow command of its own', () => {
  const { stdout } = ci('nope\n::warning::injected%0A');
  assert.doesNotMatch(stdout, /^::warning::injected/m);
});

// pre-commit installs a Node hook as a global package under a prefix of its
// own, which is where commitlint then finds what the repo's config extends.
const prefix = join(root, 'prefix');
mkdirSync(join(prefix, 'lib/node_modules/@atdr'), { recursive: true });
symlinkSync(script('..'), join(prefix, 'lib/node_modules/@atdr/github-boilerplate'));

for (const [name, files, message, passes, says] of [
  ['shared rules without a config', {}, 'feat(anything): x', true],
  ['shared rules without a config', {}, 'build: x', false, /type-enum/],
  ['the repo’s scopes', listed.files, 'feat(importers/flighty): x', true],
  ['the repo’s scopes', listed.files, 'feat(flighty): x', false, /scope "flighty"/],
  ['no scopes from an empty list', { '.commitlintrc.yaml': EMPTY }, 'feat(anything): x', true],
  ['another config', { '.commitlintrc.yaml': 'rules: {type-enum: [2, always, [x]]}\n' }, 'x: y', true],
]) {
  test(`the hook applies ${name}: ${message}`, () => {
    const cwd = checkout({ files });
    writeFileSync(join(cwd, 'message'), `${message}\n`);
    const run = spawnSync(process.execPath, [script('hook.js'), '--edit', 'message'], {
      cwd,
      env: { ...env, npm_config_prefix: prefix },
      encoding: 'utf8',
    });
    assert.equal(run.status === 0, passes, run.stdout + run.stderr);
    if (says) assert.match(run.stdout, says);
  });
}
