import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'crypto';
import fs from 'fs';
import os from 'os';
import path from 'path';
import { fileURLToPath } from 'url';
import { validateAgentDir } from '../scripts/validate.mjs';
import { build } from '../scripts/build.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const agentsDir = path.join(root, 'agents');
const slugs = fs.readdirSync(agentsDir, { withFileTypes: true }).filter((e) => e.isDirectory()).map((e) => e.name);

function tempAgent(mutate) {
  const dir = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'syn-')), 'test-agent');
  fs.mkdirSync(path.join(dir, 'skills'), { recursive: true });
  fs.writeFileSync(path.join(dir, 'agent.md'), '# Test\n');
  fs.writeFileSync(path.join(dir, 'skills', 'SKILL.md'), '# Skill\n');
  const manifest = {
    format: 'ruxt-agent-package/v3', slug: 'test-agent', name: 'Test', role: 'Tester', version: '1.0.0',
    agent: { persona: 'agent.md' }, adapters: { skill: 'skills/SKILL.md' },
    permissions: { filesystem: 'user', network: false, shell: false, desktopControl: false }
  };
  mutate?.(manifest, dir);
  fs.writeFileSync(path.join(dir, 'manifest.json'), JSON.stringify(manifest));
  return dir;
}

test('the catalog has agents', () => assert.ok(slugs.length >= 10));

for (const slug of slugs) {
  test(`${slug} passes validation`, () => {
    const v = validateAgentDir(path.join(agentsDir, slug));
    assert.deepEqual(v.errors, []);
  });
}

test('a valid temp agent passes', () => assert.equal(validateAgentDir(tempAgent()).ok, true));

test('rejects mcpServers, scripts, desktop control and slug mismatch', () => {
  assert.equal(validateAgentDir(tempAgent((m) => { m.mcpServers = { x: { command: 'node' } }; })).ok, false);
  assert.equal(validateAgentDir(tempAgent((m, d) => fs.writeFileSync(path.join(d, 'run.ps1'), 'x'))).ok, false);
  assert.equal(validateAgentDir(tempAgent((m) => { m.permissions.desktopControl = true; })).ok, false);
  assert.equal(validateAgentDir(tempAgent((m) => { m.slug = 'other'; })).ok, false);
  assert.equal(validateAgentDir(tempAgent((m, d) => fs.writeFileSync(path.join(d, 'memory.json'), '{}'))).ok, false);
});

test('build writes packages whose sha256 matches catalog.json', () => {
  const out = fs.mkdtempSync(path.join(os.tmpdir(), 'syn-dist-'));
  const catalog = build({ out });
  assert.equal(catalog.count, slugs.length);
  for (const a of catalog.agents) {
    const file = path.join(out, a.url);
    assert.equal(crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex'), a.sha256);
  }
  assert.ok(fs.existsSync(path.join(out, 'index.html')));
});
