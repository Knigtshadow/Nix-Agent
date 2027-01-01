// The light round the message box: which colour a step gets, and that its frame stays sane.
import assert from 'node:assert';
import { readFileSync } from 'node:fs';
(0, eval)(readFileSync(new URL('../Frontend/js/beam.js', import.meta.url), 'utf8'));
const { ACTS, activityOf, rim } = globalThis.beamParts;

const tool = (name, args) => activityOf('tool', { name, args });
assert.equal(tool('mcp__orion__read_file', { path: 'a.py' }), 'explore');
assert.equal(tool('write_file', { path: 'test_a.py' }), 'write');
assert.equal(tool('mcp__orion__run_command', { command: 'npm run build' }), 'run');
assert.equal(tool('run_command', '{"command":"python test_server.py"}'), 'test');
assert.equal(tool('web_search', { query: 'x' }), 'web');
assert.equal(tool('Task', {}), 'agents');
assert.equal(activityOf('tool', { name: 'read_file', parent: 't1' }), '');   // a subagent's own step
assert.equal(activityOf('approval', {}), 'ask');
assert.equal(activityOf('delta', { text: ' ' }), '');
for (const a of Object.values(ACTS)) assert.ok(a.label && a.speed >= 0 && a.lights > 0);

// the path is closed, continuous and stays on the frame
const p = rim(700, 95, 25);
let prev = p.at(0);
for (let s = 1; s <= p.len + 1; s++) {
  const q = p.at(s);
  assert.ok(Math.hypot(q[0] - prev[0], q[1] - prev[1]) < 1.01, 'jump at ' + s);
  assert.ok(q[0] > -.01 && q[0] < 700.01 && q[1] > -.01 && q[1] < 95.01);
  prev = q;
}
console.log('beam: OK');
