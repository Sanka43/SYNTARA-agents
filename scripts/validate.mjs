// Standalone validator for an agent folder (agents/<slug>/). No dependencies.
// Mirrors the safety rules of the RuXt app's manifestValidator, and is stricter on purpose:
// a public catalog must not ship executable code, so `mcpServers` and script/binary files are rejected.
import fs from 'fs';
import path from 'path';

const SLUG_RE = /^[a-z0-9][a-z0-9_-]{1,63}$/;
const FORMAT_RE = /^ruxt-agent-package\/v(\d+)$/;
const VERSION_RE = /^\d+\.\d+\.\d+$/;
// Agents that may ship Python tool servers. Everything else must be prompts/skills only.
// An entry here is a manual-review decision: read every .py file in the folder before adding or updating one.
export const TRUSTED_CODE_AGENTS = new Set(['omer-balika']);
const BLOCKED_EXT = new Set([
  '.exe', '.dll', '.bat', '.cmd', '.ps1', '.sh', '.py', '.pyc', '.pyd', '.js', '.mjs', '.cjs', '.vbs', '.msi', '.jar', '.com', '.scr', '.lnk', '.so', '.dylib'
]);
const ALWAYS_BLOCKED_EXT = new Set([...BLOCKED_EXT].filter((e) => e !== '.py'));
const AGENT_DIR_PREFIX = '${agentDir}/';
const PRIVATE_NAMES = new Set(['__pycache__', 'memory.json', 'work_log.md', '.env', 'claude.md', 'agents.md', '_runs', '_tmp', 'node_modules', '.git']);
const MAX_FILE = 1024 * 1024;
const MAX_TOTAL = 5 * 1024 * 1024;
const APPROVALS = new Set(['never', 'first-use', 'always']);

export function isSafeRelativePath(p) {
  if (typeof p !== 'string' || !p.trim()) return false;
  if (path.isAbsolute(p) || path.win32.isAbsolute(p) || path.posix.isAbsolute(p)) return false;
  if (/^[a-zA-Z]:/.test(p) || p.startsWith('\\\\') || p.startsWith('//')) return false;
  return !p.split(/[\\/]+/).includes('..');
}

function walk(dir, visit) {
  for (const name of fs.readdirSync(dir)) {
    const full = path.join(dir, name);
    const st = fs.lstatSync(full);
    visit(full, st);
    if (st.isDirectory()) walk(full, visit);
  }
}

// Trusted agents may only launch `python <script inside the package>`; no other commands.
function checkTrustedServers(servers, dir) {
  const errs = [];
  if (!servers || typeof servers !== 'object' || Array.isArray(servers)) return ['mcpServers must be an object'];
  for (const [key, conf] of Object.entries(servers)) {
    if (!conf || conf.command !== 'python') { errs.push(`mcpServers.${key}: command must be "python"`); continue; }
    const args = Array.isArray(conf.args) ? conf.args.map(String) : [];
    const script = args.find((a) => /\.py$/i.test(a));
    if (!script || !script.startsWith(AGENT_DIR_PREFIX)) { errs.push(`mcpServers.${key}: the script must live inside the package`); continue; }
    const rel = script.slice(AGENT_DIR_PREFIX.length);
    if (!isSafeRelativePath(rel) || !fs.existsSync(path.join(dir, rel))) errs.push(`mcpServers.${key}: script "${rel}" is missing`);
  }
  return errs;
}

/** @returns {{ok:boolean, errors:string[], warnings:string[], manifest:object|null}} */
export function validateAgentDir(dir) {
  const errors = [];
  const warnings = [];
  const slug = path.basename(dir);
  const manifestFile = path.join(dir, 'manifest.json');
  let manifest = null;

  if (!fs.existsSync(manifestFile)) return { ok: false, errors: ['manifest.json is missing'], warnings, manifest };
  try {
    manifest = JSON.parse(fs.readFileSync(manifestFile, 'utf8'));
  } catch (e) {
    return { ok: false, errors: [`manifest.json is not valid JSON: ${e.message}`], warnings, manifest };
  }
  if (!manifest || typeof manifest !== 'object' || Array.isArray(manifest)) {
    return { ok: false, errors: ['manifest.json must be a JSON object'], warnings, manifest: null };
  }

  const m = FORMAT_RE.exec(String(manifest.format || ''));
  const version = m ? Number(m[1]) : null;
  const strict = version !== null && version >= 3;
  if (!strict) warnings.push(`legacy or unknown format "${manifest.format ?? ''}"; use ruxt-agent-package/v3`);

  if (!SLUG_RE.test(String(manifest.slug || ''))) {
    if (strict) errors.push('slug must be 2-64 chars of a-z, 0-9, "-" or "_"');
  } else if (manifest.slug !== slug) {
    errors.push(`slug "${manifest.slug}" must match the folder name "${slug}"`);
  }
  if (!SLUG_RE.test(slug)) errors.push('folder name must be a valid slug');
  for (const key of ['name', 'role']) {
    if (typeof manifest[key] !== 'string' || !manifest[key].trim()) errors.push(`${key} is required`);
  }
  if (!VERSION_RE.test(String(manifest.version || ''))) errors.push('version must look like 1.0.0');

  const trusted = TRUSTED_CODE_AGENTS.has(slug);
  if (manifest.mcpServers !== undefined) {
    if (!trusted) errors.push('mcpServers is not allowed in the public catalog (executable code needs manual review)');
    else errors.push(...checkTrustedServers(manifest.mcpServers, dir));
  }
  if (manifest.app !== undefined && !trusted) errors.push('app integrations are not allowed in the public catalog');

  const p = manifest.permissions;
  if (strict) {
    if (!p || typeof p !== 'object' || Array.isArray(p)) {
      errors.push('permissions object is required');
    } else {
      if (p.filesystem !== undefined && !['none', 'agent', 'user'].includes(p.filesystem)) errors.push('permissions.filesystem must be none, agent or user');
      for (const flag of ['network', 'shell', 'desktopControl']) {
        if (p[flag] !== undefined && typeof p[flag] !== 'boolean') errors.push(`permissions.${flag} must be true or false`);
      }
      if (p.desktopControl === true) errors.push('desktopControl is not allowed in the public catalog');
      if (p.fsWrite !== undefined && !(Array.isArray(p.fsWrite) && p.fsWrite.every(isSafeRelativePath))) errors.push('permissions.fsWrite must be relative folders without ".."');
      for (const [tool, mode] of Object.entries(p.approval || {})) {
        if (!APPROVALS.has(mode)) errors.push(`permissions.approval.${tool} must be never, first-use or always`);
      }
    }
  } else if (Array.isArray(p)) {
    warnings.push('legacy permission list');
  }

  const persona = manifest.agent?.persona || 'agent.md';
  if (!isSafeRelativePath(persona) || !fs.existsSync(path.join(dir, persona))) errors.push(`persona file "${persona}" is missing`);
  const skill = manifest.adapters?.skill;
  if (skill !== undefined && (!isSafeRelativePath(skill) || !fs.existsSync(path.join(dir, skill)))) errors.push(`skill file "${skill}" is missing`);

  let total = 0;
  walk(dir, (full, st) => {
    const rel = path.relative(dir, full).replace(/\\/g, '/');
    const base = path.basename(full).toLowerCase();
    if (st.isSymbolicLink()) { errors.push(`${rel}: symlinks are not allowed`); return; }
    if (PRIVATE_NAMES.has(base)) { errors.push(`${rel}: private or generated file must not be published`); return; }
    if (!st.isFile()) return;
    if ((trusted ? ALWAYS_BLOCKED_EXT : BLOCKED_EXT).has(path.extname(base))) errors.push(`${rel}: executable/script files are not allowed`);
    if (st.size > MAX_FILE) errors.push(`${rel}: larger than 1 MB`);
    total += st.size;
  });
  if (total > MAX_TOTAL) errors.push('package is larger than 5 MB');

  return { ok: errors.length === 0, errors, warnings, manifest };
}
