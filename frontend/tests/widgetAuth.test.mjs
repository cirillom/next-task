import assert from 'node:assert/strict';
import test from 'node:test';
import { get } from 'svelte/store';
import { sourceModule } from './sourceModule.mjs';

const values = new Map([['next-task-widget-token', 'saved-token']]);
globalThis.location = {pathname: '/phonebox'};
globalThis.localStorage = {
  getItem: key => values.get(key) ?? null,
  setItem: (key, value) => values.set(key, value),
  removeItem: key => values.delete(key)
};
const {widgetToken} = await import(sourceModule(new URL('../src/lib/widgetAuth.ts', import.meta.url)));
const {request, ApiError} = await import(sourceModule(new URL('../src/lib/api/client.ts', import.meta.url)));

test('widget uses a persisted bearer token without cookies, and login can replace it', async t => {
  assert.equal(get(widgetToken), 'saved-token');
  t.mock.method(globalThis, 'fetch', async (_path, init) => {
    assert.equal(init.credentials, 'omit');
    assert.equal(init.headers.Authorization, 'Bearer saved-token');
    return new Response('{}');
  });
  await request('/api/tasks');
  t.mock.method(globalThis, 'fetch', async (_path, init) => {
    assert.equal(init.headers.Authorization, 'Bearer replacement');
    return new Response('{}');
  });
  await request('/api/auth/me', {headers: {Authorization: 'Bearer replacement'}});
});

test('permission failures retain the token; expiry clears storage and signs the widget out', async t => {
  widgetToken.set('restricted');
  t.mock.method(globalThis, 'fetch', async () => new Response('{}', {status: 403}));
  await assert.rejects(request('/api/tasks'), error => error instanceof ApiError && error.status === 403);
  assert.equal(get(widgetToken), 'restricted');
  t.mock.method(globalThis, 'fetch', async () => new Response('{}', {status: 401}));
  await assert.rejects(request('/api/tasks'));
  assert.equal(get(widgetToken), null);
  assert.equal(values.get('next-task-widget-token'), undefined);
});

test('an old unauthorized response cannot clear a newly entered token', async t => {
  widgetToken.set('old');
  let finish;
  t.mock.method(globalThis, 'fetch', () => new Promise(resolve => {finish = resolve;}));
  const pending = request('/api/tasks');
  widgetToken.set('new');
  finish(new Response('{}', {status: 401}));
  await assert.rejects(pending);
  assert.equal(get(widgetToken), 'new');
  assert.equal(values.get('next-task-widget-token'), 'new');
});
