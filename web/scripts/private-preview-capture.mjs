// Reserve a single private operator artifact; trusted user-owned directories only.
import { createHash, randomUUID } from 'node:crypto';
import { lstat, open, link, realpath, unlink } from 'node:fs/promises';
import { basename, dirname, isAbsolute, relative, resolve, sep } from 'node:path';

const PNG = Buffer.from([137,80,78,71,13,10,26,10]);
const CAP = 4 * 1024 * 1024;

export function captureViewport(width, height) {
  if (!Number.isInteger(width) || width < 320 || width > 1280 ||
      !Number.isInteger(height) || height < 240 || height > 900) {
    throw new Error('Screenshot viewport must be 320–1280 pixels wide and 240–900 pixels high.');
  }
  return {width,height};
}

function descendant(root, target) {
  const local = relative(root, target);
  return local === '' || (!isAbsolute(local) && local !== '..' && !local.startsWith('..' + sep));
}

async function privateParent(parent) {
  const info = await lstat(parent, {bigint:true});
  if (!info.isDirectory() || info.uid !== BigInt(process.getuid()) || (info.mode & 0o077n) ||
      await realpath(parent) !== parent) {
    throw new Error('Screenshot needs an existing owner-private directory without aliases.');
  }
  return info;
}

async function vacant(target) {
  try { await lstat(target); }
  catch (error) { if (error.code === 'ENOENT') return; throw error; }
  throw new Error('Screenshot output already exists.');
}

export async function selectCapture(output, workspace, width = 900, height = 650) {
  const viewport = captureViewport(width,height);
  if (typeof output !== 'string' || !isAbsolute(output) || output !== resolve(output) ||
      !/^[A-Za-z0-9_-][A-Za-z0-9_.-]{0,79}\.png$/.test(basename(output)) ||
      typeof workspace !== 'string' || !isAbsolute(workspace) || workspace !== resolve(workspace)) {
    throw new Error('Use absolute paths for the workspace and a new screenshot PNG.');
  }
  const directory = await lstat(workspace, {bigint:true});
  if (!directory.isDirectory() || await realpath(workspace) !== workspace) {
    throw new Error('Workspace must be an existing real directory.');
  }
  const parent = dirname(output);
  if (descendant(workspace,parent) || descendant(parent,workspace)) {
    throw new Error('Screenshot directory must be separate from the selected tool workspace.');
  }
  const expected = await privateParent(parent);
  await vacant(output);
  return {viewport, async publish(png) {
    if (!Buffer.isBuffer(png) || png.length < 45 || png.length > CAP || !png.subarray(0,8).equals(PNG) ||
        png.readUInt32BE(8) !== 13 || png.toString('ascii',12,16) !== 'IHDR' ||
        png.readUInt32BE(16) !== width || png.readUInt32BE(20) !== height) {
      throw new Error('Screenshot was not an expected bounded viewport PNG.');
    }
    const current = await privateParent(parent);
    if (current.dev !== expected.dev || current.ino !== expected.ino) throw new Error('Screenshot directory changed.');
    await vacant(output);
    const scratch = resolve(parent, '.capture-' + randomUUID());
    const fd = await open(scratch,'wx',0o600);
    try {
      try { await fd.writeFile(png); await fd.sync(); }
      finally { await fd.close(); }
      const latest = await privateParent(parent);
      if (latest.dev !== expected.dev || latest.ino !== expected.ino) throw new Error('Screenshot directory changed.');
      try { await link(scratch,output); }
      catch (error) {
        if (error.code === 'EEXIST') throw new Error('Screenshot output already exists.');
        throw error;
      }
    } finally {
      // Never remove a replacement directory's contents if the operator moved the store.
      const finalParent = await lstat(parent,{bigint:true}).catch(() => null);
      if (finalParent?.dev === expected.dev && finalParent.ino === expected.ino) await unlink(scratch);
    }
    return {width,height,bytes:png.length,sha256:createHash('sha256').update(png).digest('hex'),
      source:'playwright-chromium-viewport',authenticity:'not_attested'};
  }};
}
