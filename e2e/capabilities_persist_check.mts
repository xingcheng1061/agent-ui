/**
 * Checks that slash commands persisted by a previous CLI init are replayed in
 * the static config of a fresh WebSocket connection, before any CLI runs.
 *
 *   HOME=<temp dir> npx tsx e2e/capabilities_persist_check.mts
 *
 * The router loads its capability cache at module import, so the cache file is
 * seeded before any dynamic import. The service is started in-process here,
 * which keeps the seed → load → connect order deterministic.
 *
 * Refuses to run unless HOME points at a temp dir, so it cannot touch real data.
 */
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { WebSocket } from 'ws';

const home = os.homedir();
if (!home.startsWith(os.tmpdir())) {
	console.error(`refusing to run against HOME=${home}; point HOME at a temp dir`);
	process.exit(1);
}

const dataDir = path.join(home, '.agent-ui');
const capsFile = path.join(dataDir, 'agent-capabilities.json');
// The echo backend needs no CLI and drives the config path just like claude.
const AGENT = 'echo';
const cmds = ['/e2e-persisted-command', '/another-command'];

// The router resolves every socket's root against its allowed set. This temp
// home is the only root we want, so register it before the router loads.
process.env['AGENT_UI_ROOTS'] = home;

async function main(): Promise<void> {
	await fs.mkdir(dataDir, { recursive: true });
	await fs.writeFile(capsFile, JSON.stringify({
		[AGENT]: { slashCommands: cmds, skills: [], agents: [] },
	}), 'utf8');

	// Dynamic: the router's module-level `capabilitiesStore.load()` must see the
	// file written above. A static import would have loaded an empty cache.
	const { DATA_DIR } = await import('../server/store.js');
	assert.equal(DATA_DIR, dataDir, 'HOME did not determine the data directory');
	const { createAgentServer } = await import('../server/agent/router.js');
	const { createAgentRuntime, disposeAgentRuntime } = await import('../server/agent/runtime.js');

	const runtime = await createAgentRuntime();
	const wss = createAgentServer({ registry: runtime.registry, defaultAgent: AGENT });
	const httpServer = http.createServer((_request, response) => response.end('ok'));
	httpServer.on('upgrade', (request, socket, head) => {
		wss.handleUpgrade(request, socket, head, client => wss.emit('connection', client, request));
	});
	await new Promise<void>(resolve => httpServer.listen(0, '127.0.0.1', resolve));
	const port = (httpServer.address() as { port: number }).port;

	try {
		const ws = new WebSocket(`ws://127.0.0.1:${port}/agent?root=${encodeURIComponent(home)}`);
		const config = await new Promise<Record<string, unknown>>((resolve, reject) => {
			const timer = setTimeout(() => reject(new Error('no config frame within 8s')), 8000);
			ws.on('open', () => ws.send(JSON.stringify({ type: 'attach', sessionId: undefined })));
			ws.on('message', raw => {
				try {
					const event = JSON.parse(String(raw)) as Record<string, unknown>;
					if (event['type'] === 'config') {
						clearTimeout(timer);
						resolve(event);
					}
				} catch { /* ignore non-JSON frames */ }
			});
			ws.on('error', error => {
				clearTimeout(timer);
				reject(error);
			});
		});
		ws.close();

		const slash = config['slashCommands'];
		assert.ok(Array.isArray(slash), 'static config has no slashCommands');
		assert.deepEqual(slash, cmds, 'persisted slash commands were not replayed');
		console.log('PASS persisted slash commands replayed on a fresh WS config');
	} finally {
		await new Promise<void>(resolve => httpServer.close(() => resolve()));
		wss.close();
		await disposeAgentRuntime(runtime);
	}
}

main().catch(error => {
	console.error('FAIL', error);
	process.exit(1);
});
