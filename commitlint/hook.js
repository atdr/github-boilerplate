#!/usr/bin/env node
// commitlint for a commit-msg hook: with the repo's own config, or the shared
// one where it has none.
import { fileURLToPath } from 'node:url';
import load from '@commitlint/load';

const own = await load().catch(() => null);
// A config that fails to load is left for commitlint to report.
if (own && Object.keys(own.rules).length === 0) {
  process.argv.push('--config', fileURLToPath(new URL('./config.js', import.meta.url)));
}
await import('@commitlint/cli/cli.js');
