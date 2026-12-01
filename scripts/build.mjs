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

  const catalog = { schema: 1, count: agents.length, agents };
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
