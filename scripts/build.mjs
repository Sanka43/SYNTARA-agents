#!/usr/bin/env node
// Validate every agents/<slug>/ folder, pack it to dist/packages/<slug>.ruxt, and write dist/catalog.json
// (with sha256 per package) plus the static site. Fails on the first invalid agent so nothing broken is published.
//   node scripts/build.mjs
import { execFileSync } from 'child_process';
import crypto from 'crypto';
import fs from 'fs';
import os from 'os';
import path from 'path';
import { fileURLToPath } from 'url';
import { validateAgentDir } from './validate.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const agentsDir = path.join(root, 'agents');
const dist = path.join(root, 'dist');

// Same archive layout the RuXt app's createArchive() writes: a tar of the agent folder contents.
// On Windows use the OS bsdtar explicitly (a GNU tar from Git for Windows misreads "C:\" paths).
const TAR = (() => {
  if (process.platform === 'win32') {
    const sys = path.join(process.env.SystemRoot || 'C:\\Windows', 'System32', 'tar.exe');
    if (fs.existsSync(sys)) return sys;
  }
  return 'tar';
})();

function pack(srcDir, outFile) {
  execFileSync(TAR, ['-cf', outFile, '-C', srcDir, '.'], { stdio: 'pipe' });
}

function sha256(file) {
  return crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
}

// A team bundle (.ruxtteam) is a tar holding team.json and packages/<slug>.ruxt for every member, so a whole
// team can be downloaded and installed in one step. The app checks each member's sha256 against team.json.
const TEAM_ID_RE = /^[a-z0-9][a-z0-9-]{1,40}$/;
const MAX_TEAM_MEMBERS = 25;

export function loadTeamDefs(teamsDir = path.join(root, 'teams')) {
  if (!fs.existsSync(teamsDir)) return [];
  return fs.readdirSync(teamsDir).filter((f) => f.endsWith('.json')).sort().map((f) => {
    const def = JSON.parse(fs.readFileSync(path.join(teamsDir, f), 'utf8'));
    if (def.id !== f.replace(/\.json$/, '') || !TEAM_ID_RE.test(def.id)) throw new Error(`teams/${f}: id must equal the file name`);
    for (const k of ['name', 'description', 'lead']) if (typeof def[k] !== 'string' || !def[k].trim()) throw new Error(`teams/${f}: ${k} is required`);
    return def;
  });
}

export function buildTeams(agents, out, defs = loadTeamDefs()) {
  fs.mkdirSync(path.join(out, 'teams'), { recursive: true });
  const teams = [];
  for (const def of defs) {
    const members = agents.filter((a) => a.team === def.id);
    if (!members.length) throw new Error(`team ${def.id} has no agents (set "team" in their manifest.json)`);
    if (members.length > MAX_TEAM_MEMBERS) throw new Error(`team ${def.id} has more than ${MAX_TEAM_MEMBERS} agents`);
    const codeAgent = members.find((a) => a.runsCode);
    if (codeAgent) throw new Error(`team ${def.id}: ${codeAgent.slug} runs code and cannot be part of a team bundle`);
    if (!members.some((a) => a.slug === def.lead)) throw new Error(`team ${def.id}: lead "${def.lead}" is not a member`);
    const order = Array.isArray(def.order) ? def.order : members.map((a) => a.slug);
    const bySlug = Object.fromEntries(members.map((a) => [a.slug, a]));
    if (order.length !== members.length || order.some((s) => !bySlug[s]) || new Set(order).size !== order.length) {
      throw new Error(`team ${def.id}: "order" must list each member exactly once`);
    }
    const ordered = order.map((s) => bySlug[s]);

    const stage = fs.mkdtempSync(path.join(os.tmpdir(), 'syn-team-'));
    try {
      fs.mkdirSync(path.join(stage, 'packages'));
      for (const a of ordered) fs.copyFileSync(path.join(out, a.url), path.join(stage, 'packages', a.packageFile));
      const teamJson = {
        schema: 1, id: def.id, name: def.name, description: def.description, lead: def.lead,
        members: ordered.map((a) => ({ slug: a.slug, name: a.name, role: a.role, version: a.version, file: `packages/${a.packageFile}`, sha256: a.sha256, size: a.size }))
      };
      fs.writeFileSync(path.join(stage, 'team.json'), JSON.stringify(teamJson, null, 2) + '\n');
      const bundle = path.join(out, 'teams', `${def.id}.ruxtteam`);
      pack(stage, bundle);
      teams.push({
        id: def.id, name: def.name, description: def.description, lead: def.lead,
        members: ordered.map((a) => a.slug), count: ordered.length,
        bundle: `teams/${def.id}.ruxtteam`, sha256: sha256(bundle), size: fs.statSync(bundle).size,
        permissions: {
          network: ordered.some((a) => a.permissions.network),
          shell: ordered.some((a) => a.permissions.shell)
        }
      });
    } finally {
      fs.rmSync(stage, { recursive: true, force: true });
    }
  }
  return teams;
}

export function build({ out = dist } = {}) {
  fs.rmSync(out, { recursive: true, force: true });
  fs.mkdirSync(path.join(out, 'packages'), { recursive: true });
  fs.mkdirSync(path.join(out, 'avatars'), { recursive: true });

  const slugs = fs.readdirSync(agentsDir, { withFileTypes: true }).filter((e) => e.isDirectory()).map((e) => e.name).sort();
  const agents = [];
  const failures = [];

  for (const slug of slugs) {
    const dir = path.join(agentsDir, slug);
    const verdict = validateAgentDir(dir);
    for (const w of verdict.warnings) console.warn(`warn  ${slug}: ${w}`);
    if (!verdict.ok) { failures.push(...verdict.errors.map((e) => `${slug}: ${e}`)); continue; }

    const m = verdict.manifest;
    const packageFile = `${slug}.ruxt`;
    const outFile = path.join(out, 'packages', packageFile);
    pack(dir, outFile);

    let avatar = null;
    for (const ext of ['.png', '.jpg', '.jpeg', '.webp', '.svg']) {
      const a = path.join(dir, `avatar${ext}`);
      if (fs.existsSync(a)) { fs.copyFileSync(a, path.join(out, 'avatars', `${slug}${ext}`)); avatar = `avatars/${slug}${ext}`; break; }
    }

    agents.push({
      slug,
      name: m.name,
      role: m.role,
      headline: m.headline || m.description || '',
      bio: m.description || m.headline || '',
      category: m.category || 'Engineering',
      version: m.version,
      tags: Array.isArray(m.tags) ? m.tags : [],
      team: m.team?.id || null,
      runsCode: Boolean(m.mcpServers && Object.keys(m.mcpServers).length),
      avatar,
      packageFile,
      url: `packages/${packageFile}`,
      sha256: sha256(outFile),
      size: fs.statSync(outFile).size,
      permissions: {
        filesystem: m.permissions?.filesystem || 'none',
        network: m.permissions?.network === true,
        shell: m.permissions?.shell === true,
        apps: Array.isArray(m.permissions?.apps) ? m.permissions.apps : []
      }
    });
  }

  if (failures.length) throw new Error(`invalid agents:\n  ${failures.join('\n  ')}`);

  const teams = buildTeams(agents, out);
  const catalog = { schema: 1, count: agents.length, agents, teams };
  fs.writeFileSync(path.join(out, 'catalog.json'), JSON.stringify(catalog, null, 2) + '\n');
  fs.cpSync(path.join(root, 'site'), out, { recursive: true });
  fs.writeFileSync(path.join(out, '.nojekyll'), '');
  return catalog;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const catalog = build();
    console.log(`built ${catalog.count} agents into ${path.relative(root, dist)}/`);
  } catch (err) {
    console.error(`build: ${err.message}`);
    process.exit(1);
  }
}
