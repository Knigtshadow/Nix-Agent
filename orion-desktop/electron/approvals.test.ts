import { test } from 'node:test';
import assert from 'node:assert/strict';
import { ApprovalBroker } from './approvals.ts';

test('answers once, ignores unknown ids', () => {
  const seen: string[] = [];
  const broker = new ApprovalBroker();
  broker.open('a', d => seen.push(d));
  assert.equal(broker.resolve('nope', 'allow'), false);
  assert.equal(broker.resolve('a', 'allow'), true);
  assert.equal(broker.resolve('a', 'deny'), false);
  assert.deepEqual(seen, ['allow']);
});

test('denies on timeout and on shutdown', async () => {
  const seen: string[] = [];
  const broker = new ApprovalBroker(10);
  broker.open('slow', d => seen.push(`slow:${d}`));
  await new Promise(r => setTimeout(r, 40));
  broker.open('open', d => seen.push(`open:${d}`));
  broker.denyAll();
  assert.deepEqual(seen, ['slow:deny', 'open:deny']);
});
