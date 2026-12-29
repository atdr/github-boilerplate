// The commit rules every repo shares. A repo extends this in .commitlintrc.yaml
// and adds only its own scopes, as `atdr/scope-enum` (STANDARDS.md, Commit
// scopes).

// Used by Dependabot and release-please, so no repo has to list them.
const COMMON_SCOPES = ['main', 'deps', 'deps-dev'];
// Their scopes name a file or a workflow (`docs(readme)`), not a part of the
// project, and neither type reaches the changelog.
const FREE_TYPES = ['ci', 'docs'];

// Not commitlint's own scope-enum: a repo that sets a rule replaces the shared
// value, so it would lose the common scopes. That one also splits a scope on
// `/`, which is a path here: `importers/flighty` is one scope.
function scopeEnum({ type, scope }, _when, own = []) {
  // A repo that lists none has none checked.
  if (!scope || own.length === 0 || FREE_TYPES.includes(type)) return [true];
  const allowed = [...COMMON_SCOPES, ...own];
  const unknown = scope.split(',').map((s) => s.trim()).filter((s) => !allowed.includes(s));
  return [
    unknown.length === 0,
    `scope "${unknown.join(', ')}" is not one of ${allowed.join(', ')}: use one of them, leave ` +
      'it out, or add it to atdr/scope-enum in the commitlint config',
  ];
}

export default {
  extends: ['@commitlint/config-conventional'],
  plugins: [{ rules: { 'atdr/scope-enum': scopeEnum } }],
  rules: {
    // The one list of types. scripts/check-conventions.py holds a copy, and
    // tests/ fails if they disagree.
    'type-enum': [2, 'always', ['feat', 'fix', 'perf', 'refactor', 'test', 'docs', 'chore', 'ci']],
  },
  // Dependabot bodies embed release-note URLs longer than body-max-line-length,
  // and cannot be rewrapped.
  ignores: [(message) => message.includes('Signed-off-by: dependabot[bot]')],
};
