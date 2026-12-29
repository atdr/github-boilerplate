// Run by reusable-commit-messages.yml in the caller's checkout: checks the pull
// request's title ($TITLE) and every commit on its branch.
//
// The rules always come from config.js. A repo's own config adds its scopes and
// can change nothing else.
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import lint from '@commitlint/lint';
import load from '@commitlint/load';
import { repoScopes } from './repo-config.js';

// What a title has to get right for release-please to read it. The rest of
// config-conventional is about style, and rejects titles Dependabot writes
// (`ci: Bump the ...`).
const TITLE_RULES = ['type-enum', 'type-empty', 'subject-empty'];
const RULE = 'atdr/scope-enum';

// Titles, commits and scopes hold whatever their author wrote. A newline in one
// would let it start a workflow command of its own.
const escape = (text) =>
  text.replace(/%/g, '%25').replace(/\r/g, '%0D').replace(/\n/g, '%0A');
const annotate = (level, text) => console.log(`::${level}::${escape(text)}`);

// Loaded from this directory, not the pull request's checkout: commitlint reads
// configs with cosmiconfig, which runs a `.config/config.js` it finds in the
// current directory, whatever file it is asked for.
const repo = process.cwd();
process.chdir(fileURLToPath(new URL('.', import.meta.url)));
const shared = await load({}, { file: fileURLToPath(new URL('./config.js', import.meta.url)) });
process.chdir(repo);
const scopes = repoScopes(repo);
const withScopes = (rules, level) =>
  scopes ? { ...rules, [RULE]: [level, 'always', scopes] } : rules;
const options = { plugins: shared.plugins, parserOpts: shared.parserPreset?.parserOpts };

let failed = false;
function report(what, { errors, warnings }) {
  for (const { message } of errors) annotate('error', `${what}: ${message}`);
  for (const { message } of warnings) annotate('warning', `${what}: ${message}`);
  if (errors.length > 0) failed = true;
}

const title = process.env.TITLE;
if (!title) throw new Error('TITLE is not set: this runs on pull_request events only');
const titleRules = Object.fromEntries(TITLE_RULES.map((name) => [name, shared.rules[name]]));
report(
  `PR title "${title}"`,
  // Not commitlint's default ignores either, which pass `Revert "..."`: on main
  // that is a commit release-please cannot read.
  await lint(title, withScopes(titleRules, 2), { ...options, defaultIgnores: false }),
);

// HEAD is the merge of the branch into its base that GitHub made for this run.
const git = (...args) => execFileSync('git', args, { encoding: 'utf8', maxBuffer: 2 ** 28 });
const commits = git('log', '-z', '--format=%h%n%B', 'HEAD^1..HEAD^2').split('\0').filter(Boolean);
if (commits.length === 0) throw new Error('found no commits to check');
for (const commit of commits) {
  const [sha] = commit.split('\n', 1);
  const message = commit.slice(sha.length + 1);
  const [header] = message.split('\n', 1);
  // An unlisted scope only warns here: fixing it means rewriting the branch,
  // and the squash drops it anyway.
  report(
    `${sha} "${header}"`,
    await lint(message, withScopes(shared.rules, 1), { ...options, ignores: shared.ignores }),
  );
}

console.log(
  `Checked the title and ${commits.length} commit(s)` +
    (scopes ? `, with the scopes ${escape(scopes.join(', '))}.` : '. The repo lists no scopes.'),
);
process.exitCode = failed ? 1 : 0;
