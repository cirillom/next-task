import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import ts from 'typescript';

function moduleUrl(name, replacements = []) {
  let source = readFileSync(new URL(`../src/lib/${name}.ts`, import.meta.url), 'utf8');
  for (const [from, to] of replacements) source = source.replace(from, to);
  const compiled = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 }
  }).outputText;
  return `data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`;
}

const { cleanTasksView } = await import(moduleUrl('tasksView', [['./tagScope', moduleUrl('tagScope')]]));

test('saved Tasks filters and sorting survive a reload', () => {
  const view = {
    status: 'abandoned',
    blocked: 'blocked',
    scope: { include_tag_ids: [1], exclude_tag_ids: [2], tag_match: 'any' },
    sortField: 'due_date',
    sortDirection: 'asc'
  };
  assert.deepEqual(cleanTasksView(JSON.parse(JSON.stringify(view))), view);
});

test('missing or unknown saved Tasks options use the defaults', () => {
  const defaults = {
    status: 'unfinished',
    blocked: 'all',
    scope: { include_tag_ids: [], exclude_tag_ids: [], tag_match: 'all' },
    sortField: 'score',
    sortDirection: 'desc'
  };
  assert.deepEqual(cleanTasksView(null), defaults);
  assert.deepEqual(cleanTasksView({ status: 'gone', blocked: 1, sortField: 'x' }), defaults);
});
