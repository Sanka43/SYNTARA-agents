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

test('the catalog has agents', () => assert.ok(slugs.length >= 22));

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

test('Omer Balika is a standalone code agent; the Dev Team has no code and no Blender', () => {
  const out = fs.mkdtempSync(path.join(os.tmpdir(), 'syn-dist-'));
  const { agents } = build({ out });
  const bySlug = Object.fromEntries(agents.map((a) => [a.slug, a]));
  assert.equal(bySlug['omer-balika'].team, null);
  assert.equal(bySlug['omer-balika'].runsCode, true);
  const team = agents.filter((a) => a.team === 'dev-team');
  assert.equal(team.length, 10);
  assert.ok(!team.some((a) => a.slug === 'omer-balika' || a.runsCode));
  const marketing = agents.filter((a) => a.team === 'marketing-team');
  assert.equal(marketing.length, 11);
  assert.ok(marketing.every((a) => !a.runsCode && a.category === 'Marketing'));
  assert.equal(new Set(agents.map((a) => a.slug)).size, agents.length);
  assert.deepEqual(agents.filter((a) => a.runsCode).map((a) => a.slug), ['omer-balika']);
});

test('only allowlisted agents may run code, and only a python script inside the package', () => {
  const python = { command: 'python', args: ['${agentDir}/mcp/x.py'] };
  const withServer = (m, d) => { fs.mkdirSync(path.join(d, 'mcp')); fs.writeFileSync(path.join(d, 'mcp', 'x.py'), '#'); m.mcpServers = { x: python }; };
  // not on the allowlist: rejected even though it looks harmless
  assert.equal(validateAgentDir(tempAgent(withServer)).ok, false);

  // the allowlisted agent, with its launch command tampered with, is rejected
  const copyOmer = (mutate) => {
    const dir = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'syn-omer-')), 'omer-balika');
    fs.cpSync(path.join(agentsDir, 'omer-balika'), dir, { recursive: true });
    const mf = path.join(dir, 'manifest.json');
    const m = JSON.parse(fs.readFileSync(mf, 'utf8'));
    mutate(m);
    fs.writeFileSync(mf, JSON.stringify(m));
    return dir;
  };
  assert.equal(validateAgentDir(copyOmer(() => {})).ok, true);
  assert.equal(validateAgentDir(copyOmer((m) => { m.mcpServers.blender.command = 'powershell'; })).ok, false);
  assert.equal(validateAgentDir(copyOmer((m) => { m.mcpServers.blender.args = ['C:/evil.py']; })).ok, false);
  assert.equal(validateAgentDir(copyOmer((m) => { m.permissions.desktopControl = true; })).ok, false);
});

import { execFileSync } from 'child_process';
import { buildTeams } from '../scripts/build.mjs';

const untar = (file) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'syn-untar-'));
  fs.copyFileSync(file, path.join(dir, 'x.tar'));
  execFileSync('tar', ['-xf', 'x.tar'], { cwd: dir });
  fs.rmSync(path.join(dir, 'x.tar'));
  return dir;
};
const sha = (b) => crypto.createHash('sha256').update(b).digest('hex');

test('catalog lists both teams with bundles whose sha256 and members are correct', () => {
  const out = fs.mkdtempSync(path.join(os.tmpdir(), 'syn-dist-'));
  const catalog = build({ out });
  assert.deepEqual(catalog.teams.map((t) => [t.id, t.count]), [['dev-team', 10], ['marketing-team', 11]]);
  for (const t of catalog.teams) {
    const bundle = path.join(out, t.bundle);
    assert.equal(sha(fs.readFileSync(bundle)), t.sha256);
    const dir = untar(bundle);
    const teamJson = JSON.parse(fs.readFileSync(path.join(dir, 'team.json'), 'utf8'));
    assert.equal(teamJson.id, t.id);
    assert.equal(teamJson.lead, t.lead);
    assert.deepEqual(teamJson.members.map((m) => m.slug), t.members);
    for (const m of teamJson.members) {
      assert.equal(sha(fs.readFileSync(path.join(dir, m.file))), m.sha256, `${m.slug} hash inside the bundle`);
      const listed = catalog.agents.find((a) => a.slug === m.slug);
      assert.equal(listed.sha256, m.sha256, `${m.slug} matches the single-agent download`);
    }
    assert.equal(t.members.includes('omer-balika'), false);
  }
});

test('buildTeams rejects code-running members, a missing lead and a bad order', () => {
  const out = fs.mkdtempSync(path.join(os.tmpdir(), 'syn-teams-'));
  fs.mkdirSync(path.join(out, 'packages'));
  const mk = (slug, extra = {}) => {
    fs.writeFileSync(path.join(out, 'packages', `${slug}.ruxt`), slug);
    return { slug, name: slug, role: 'r', version: '1.0.0', team: 't-team', runsCode: false, packageFile: `${slug}.ruxt`, url: `packages/${slug}.ruxt`, sha256: sha(slug), size: slug.length, permissions: { network: false, shell: false }, ...extra };
  };
  const def = { id: 't-team', name: 'T', description: 'd', lead: 'a-agent' };
  assert.equal(buildTeams([mk('a-agent'), mk('b-agent')], out, [def])[0].count, 2);
  assert.throws(() => buildTeams([mk('a-agent'), mk('b-agent', { runsCode: true })], out, [def]), /runs code/);
  assert.throws(() => buildTeams([mk('b-agent')], out, [def]), /lead/);
  assert.throws(() => buildTeams([mk('a-agent'), mk('b-agent')], out, [{ ...def, order: ['a-agent'] }]), /order/);
  assert.throws(() => buildTeams([], out, [def]), /no agents/);
});
