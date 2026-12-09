/**
 * Checks that slash commands persisted by a previous CLI init are replayed in
 * the static config of a fresh WebSocket connection, before any CLI runs.
 *
 *   HOME=<temp dir> AGENT_UI_PORT=4798 npx tsx e2e/capabilities_persist_check.mts
 *
 * Refuses to run unless HOME points at a temp dir, so it cannot touch real data.
 */
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { WebSocket } from 'ws';

const home = os.homedir();
if (!home.startsWith(os.tmpdir())) {
	console.error(`refusing to run against HOME=${home}; point HOME at a temp dir`);
	process.exit(1);
}

const PORT = Number(process.env['AGENT_UI_PORT'] ?? '4798');
const dataDir = path.join(home, '.agent-ui');
const capsFile = path.join(dataDir, 'agent-capabilities.json');
const cmds = ['/e2e-persisted-command', '/another-command'];

async function main(): Promise<void> {
	await fs.mkdir(dataDir, { recursive: true });
	await fs.writeFile(capsFile, JSON.stringify({
		default: { slashCommands: cmds, skills: [], agents: [] },
	}), 'utf8');

	// The caller starts the server after seeding this file. Connect and read
	// the first config frame the router pushes on attach.
	const ws = new WebSocket(`ws://127.0.0.1:${PORT}/agent`);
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
		ws.on('error', reject);
	});
	ws.close();

	const slash = config['slashCommands'];
	assert.ok(Array.isArray(slash), 'static config has no slashCommands');
	assert.deepEqual(slash, cmds, 'persisted slash commands were not replayed');
	console.log('PASS persisted slash commands replayed on a fresh WS config');
}

main().catch(error => {
	console.error('FAIL', error);
	process.exit(1);
});
