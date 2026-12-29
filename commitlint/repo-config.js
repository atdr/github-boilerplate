import { cosmiconfig } from 'cosmiconfig';

const SHARED = '@atdr/github-boilerplate/commitlint';
const RULE = 'atdr/scope-enum';

// The places commitlint looks that hold data, in its order. Not the ones that
// hold code: in CI that would be the pull request's.
const search = (repo) =>
  cosmiconfig('commitlint', {
    searchPlaces: [
      'package.json',
      'package.yaml',
      '.commitlintrc',
      '.commitlintrc.json',
      '.commitlintrc.yaml',
      '.commitlintrc.yml',
    ],
    stopDir: repo,
  }).search(repo);

/**
 * The scopes a repo lists, or null where it lists none: with no config, one
 * that does not extend the shared one, or the rule left out or switched off.
 */
export async function repoScopes(repo) {
  const found = await search(repo);
  if (!found || found.isEmpty) return null;
  if (![found.config.extends].flat().includes(SHARED)) return null;
  const rule = found.config.rules?.[RULE];
  if (rule === undefined || (Array.isArray(rule) && rule[0] === 0)) return null;
  const [level, when, scopes] = Array.isArray(rule) ? rule : [];
  const strings = Array.isArray(scopes) && scopes.every((scope) => typeof scope === 'string');
  if (![1, 2].includes(level) || when !== 'always' || !strings) {
    throw new Error(`${found.filepath}: ${RULE} must look like [2, always, [one, two]]`);
  }
  return scopes;
}
