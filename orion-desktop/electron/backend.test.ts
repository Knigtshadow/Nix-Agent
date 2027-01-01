import { after, test } from 'node:test';
import { spawnSync } from 'node:child_process';
import assert from 'node:assert/strict';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { createServer, type Server } from 'node:http';
import type { AddressInfo } from 'node:net';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { hasServer, isOrion, orionPort, serverEnv, startServer } from './backend.ts';

const servers: Server[] = [];
const roots: string[] = [];
const started: number[] = [];

const serve = (html: string): Promise<number> => new Promise(resolve => {
  const server = createServer((_req, res) => res.end(html));
  servers.push(server);
  server.listen(0, '127.0.0.1', () => resolve((server.address() as AddressInfo).port));
});

async function freePort(): Promise<number> {
  const port = await serve('');
  await new Promise(done => servers.pop()!.close(done));
  return port;
}

/** A project folder whose tools/server.py is the given stand-in. */
function fakeProject(body: string): string {
  const root = mkdtempSync(join(tmpdir(), 'orion-backend-'));
  roots.push(root);
  mkdirSync(join(root, 'tools'));
  writeFileSync(join(root, 'tools', 'server.py'), body);
  return root;
}

const FAKE_SERVER = `
import json, os
from http.server import BaseHTTPRequestHandler, HTTPServer
json.dump({k: v for k, v in os.environ.items() if k.startswith(('ORION_', 'PYTHON'))}, open('env.json', 'w'))
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b'<title>Orion</title>')
    def log_message(self, *a): pass
HTTPServer.allow_reuse_address = False
HTTPServer((os.environ['ORION_HOST'], int(os.environ['ORION_PORT'])), H).serve_forever()
`;

after(async () => {
  for (const pid of started) try { process.kill(pid); } catch { /* already gone */ }
  await new Promise(done => setTimeout(done, 1000)); /* Windows frees their folders a moment later */
  for (const server of servers) server.close();
  for (const root of roots) rmSync(root, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
});

test('port: 8082 unless ORION_PORT is set', () => {
  assert.equal(orionPort({}), 8082);
  assert.equal(orionPort({ ORION_PORT: '9000' }), 9000);
  assert.equal(orionPort({ ORION_PORT: 'nope' }), 8082);
});

test('only a page titled Orion counts', async () => {
  assert.equal(await isOrion(await serve('<title>Something else</title>')), false);
  assert.equal(await isOrion(await freePort()), false);
  assert.equal(await isOrion(await serve('<html><title>Orion</title></html>')), true);
});

test('a server that never answers is not waited on', async () => {
  const silent = createServer(() => { /* no reply */ });
  await new Promise<void>(done => silent.listen(0, '127.0.0.1', done));
  assert.equal(await isOrion((silent.address() as AddressInfo).port, 200), false);
  silent.closeAllConnections();
  silent.close();
});

test('an existing engine proxy is kept, otherwise the usual one is set', () => {
  assert.equal(serverEnv('C:\\x', 8082, { ORION_ENGINE_PROXY: 'http://p' })['ORION_ENGINE_PROXY'], 'http://p');
  assert.equal(serverEnv('C:\\x', 8082, {})['ORION_ENGINE_PROXY'], 'http://127.0.0.1:8645');
});

test('a started server gets its environment and outlives the app', async () => {
  const root = fakeProject(FAKE_SERVER);
  assert.equal(hasServer(root), true);
  const port = await freePort();
  /* A separate process stands in for the app, and has exited by the time spawnSync returns. */
  const app = spawnSync(process.execPath, ['--input-type=module', '-e',
    `const { startServer } = await import(${JSON.stringify(new URL('./backend.ts', import.meta.url).href)});
     console.log(await startServer(${JSON.stringify(root)}, ${port}));`], { encoding: 'utf8' });
  const pid = Number(app.stdout.trim());
  assert.ok(pid > 0, app.stderr);
  started.push(pid);
  assert.equal(await isOrion(port), true);
  const env = JSON.parse(readFileSync(join(root, 'env.json'), 'utf8')) as Record<string, string>;
  assert.equal(env['ORION_HOST'], '127.0.0.1');
  assert.equal(env['ORION_PORT'], String(port));
  assert.equal(env['ORION_WORKSPACE'], root);
  assert.equal(env['PYTHONUTF8'], '1');
  assert.equal(env['PYTHONIOENCODING'], 'utf-8');
});

test('two apps starting together share one server', async () => {
  const root = fakeProject(FAKE_SERVER);
  const port = await freePort();
  const pids = await Promise.all([startServer(root, port), startServer(root, port)]);
  started.push(...pids.filter(pid => pid !== undefined));
  await new Promise(done => setTimeout(done, 1500));
  const running = pids.filter(pid => { try { process.kill(pid!, 0); return true; } catch { return false; } });
  assert.equal(running.length, 1);
  assert.equal(await isOrion(port), true);
});

test('a server that dies while starting is reported', async () => {
  const root = fakeProject('raise SystemExit(1)');
  await assert.rejects(startServer(root, await freePort(), 3), /stopped while starting/);
});
