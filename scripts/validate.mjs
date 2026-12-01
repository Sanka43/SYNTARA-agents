// Standalone validator for an agent folder (agents/<slug>/). No dependencies.
// Mirrors the safety rules of the RuXt app's manifestValidator, and is stricter on purpose:
// a public catalog must not ship executable code, so `mcpServers` and script/binary files are rejected.
import fs from 'fs';
import path from 'path';

const SLUG_RE = /^[a-z0-9][a-z0-9_-]{1,63}$/;
const FORMAT_RE = /^ruxt-agent-package\/v(\d+)$/;
const VERSION_RE = /^\d+\.\d+\.\d+$/;
const BLOCKED_EXT = new Set([
  '.exe', '.dll', '.bat', '.cmd', '.ps1', '.sh', '.py', '.js', '.mjs', '.cjs', '.vbs', '.msi', '.jar', '.com', '.scr', '.lnk', '.so', '.dylib'
]);
const PRIVATE_NAMES = new Set(['memory.json', 'work_log.md', '.env', 'claude.md', 'agents.md', '_runs', '_tmp', 'node_modules', '.git']);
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

  if (manifest.mcpServers !== undefined) errors.push('mcpServers is not allowed in the public catalog (executable code needs manual review)');
  if (manifest.app !== undefined) errors.push('app integrations are not allowed in the public catalog');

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
    if (BLOCKED_EXT.has(path.extname(base))) errors.push(`${rel}: executable/script files are not allowed`);
    if (st.size > MAX_FILE) errors.push(`${rel}: larger than 1 MB`);
    total += st.size;
  });
  if (total > MAX_TOTAL) errors.push('package is larger than 5 MB');

  return { ok: errors.length === 0, errors, warnings, manifest };
}
