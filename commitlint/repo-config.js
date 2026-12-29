import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { load } from 'js-yaml';

const SHARED = '@atdr/github-boilerplate/commitlint';
const RULE = 'atdr/scope-enum';

// The places commitlint looks that hold data, in its order. Not the ones that
// hold code: in CI that would be the pull request's. Nor cosmiconfig, which
// commitlint uses to read them: it runs code that a data file names in
// `$import`, or that it finds in `.config/`.
const PACKAGES = ['package.json', 'package.yaml'];
const PLACES = [
  ...PACKAGES,
  '.commitlintrc',
  '.commitlintrc.json',
  '.commitlintrc.yaml',
  '.commitlintrc.yml',
];

/** The first config found, as { name, config }. An empty file is passed over. */
function search(repo) {
  for (const name of PLACES) {
    const path = join(repo, name);
    if (!existsSync(path)) continue;
    const text = readFileSync(path, 'utf8');
    const json = name.endsWith('.json');
    // Not in JSON, where a comment is an error to report.
    if (!(json ? /\S/ : /^[ \t]*[^\s#]/m).test(text)) continue;
    const data = json ? JSON.parse(text) : load(text);
    const config = PACKAGES.includes(name) ? data?.commitlint : data;
    if (config) return { name, config };
  }
  return null;
}

/**
 * The scopes a repo lists, or null where it lists none: with no config, one
 * that does not extend the shared one, or the rule left out, empty or off.
 */
export function repoScopes(repo) {
  const found = search(repo);
  if (!found) return null;
  if (![found.config.extends].flat().includes(SHARED)) return null;
  const rule = found.config.rules?.[RULE];
  if (rule === undefined || (Array.isArray(rule) && rule[0] === 0)) return null;
  const [level, when, scopes] = Array.isArray(rule) ? rule : [];
  const strings = Array.isArray(scopes) && scopes.every((scope) => typeof scope === 'string');
  if (![1, 2].includes(level) || when !== 'always' || !strings) {
    throw new Error(`${found.name}: ${RULE} must look like [2, always, [one, two]]`);
  }
  return scopes.length > 0 ? scopes : null;
}
