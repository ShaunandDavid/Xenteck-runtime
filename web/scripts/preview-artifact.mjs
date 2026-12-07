// One reviewed local download. No browser download manager or filename authority.
import { randomUUID } from 'node:crypto';
import { constants } from 'node:fs';
import { link, lstat, open, realpath, unlink } from 'node:fs/promises';
import http from 'node:http';
import { basename, dirname, isAbsolute, relative, resolve, sep } from 'node:path';

const LIMIT = 4 * 1024 * 1024;
const ATTACHMENT = /^attachment(?:\s*;\s*filename="[A-Za-z0-9_.-]{1,100}")?$/i;
class StoreError extends Error {}

export function readArtifact(url, signal) {
  if (!(url instanceof URL) || url.protocol !== 'http:' || url.hostname !== '127.0.0.1' || !url.port ||
      url.username || url.password || url.search || url.hash || !/^\/[A-Za-z0-9_./~-]+$/.test(url.pathname)) {
    return Promise.reject(new Error('Artifact transfer requires an exact literal-loopback path.'));
  }
  return new Promise((resolve, reject) => {
    const refused = () => reject(new Error('Unsupported, incomplete or oversized artifact response.'));
    // Only called with an already reviewed literal-loopback URL.
    const req = http.get({hostname:'127.0.0.1', port:url.port, path:url.pathname,
      agent:false, signal, maxHeaderSize:8192, headers:{'Accept-Encoding':'identity'}}, res => {
      res.on('error', refused);
      res.on('aborted', refused);
      const kinds = res.headersDistinct;
      const one = name => kinds[name]?.length === 1 ? kinds[name][0] : undefined;
      const length = one('content-length');
      if (res.statusCode !== 200 || one('content-type')?.toLowerCase() !== 'application/octet-stream' ||
          !ATTACHMENT.test(one('content-disposition') ?? '') ||
          (kinds['content-encoding'] && one('content-encoding') !== 'identity') ||
          (kinds['content-length'] && (!/^[1-9][0-9]{0,6}$/.test(length ?? '') || Number(length) > LIMIT))) {
        refused();
        res.destroy();
        return;
      }
      let size = 0;
      const parts = [];
      res.on('data', part => {
        size += part.length;
        if (size > LIMIT) { refused(); res.destroy(); }
        else parts.push(part);
      });
      res.on('end', () => {
        if (!res.complete || !size || size > LIMIT || (length !== undefined && Number(length) !== size)) {
          refused();
        } else resolve(Buffer.concat(parts, size));
      });
    });
    req.on('error', refused);
  });
}

const absolute = path => typeof path === 'string' && isAbsolute(path) && resolve(path) === path;
const overlaps = (parent, child) => {
  const rel = relative(parent, child);
  return !isAbsolute(rel) && rel !== '..' && !rel.startsWith('..'+sep);
};
const same = (a,b) => a?.dev === b.dev && a?.ino === b.ino;

async function directory(path, privateOnly) {
  const info = await lstat(path, {bigint:true});
  if (!info.isDirectory() || await realpath(path) !== path ||
      (privateOnly && (info.uid !== BigInt(process.getuid()) || (info.mode & 0o777n) !== 0o700n))) {
    throw new StoreError('Use existing real directories and an operator-owned 0700 artifact parent.');
  }
  return info;
}

async function vacant(path) {
  try { await lstat(path); }
  catch (error) { if (error.code === 'ENOENT') return; throw error; }
  throw new StoreError('Artifact output already exists.');
}

export async function selectArtifact(output, workspace) {
  try {
    if (process.platform !== 'linux' || !absolute(output) || !absolute(workspace) ||
        !/^[A-Za-z0-9_-][A-Za-z0-9_.-]{0,79}\.bin$/.test(basename(output))) {
      throw new StoreError('On Linux, use absolute paths for the workspace and a new .bin artifact.');
    }
    const parent = dirname(output);
    if (overlaps(workspace,parent) || overlaps(parent,workspace)) {
      throw new StoreError('Artifact storage must be separate from the selected workspace.');
    }
    const expectedWorkspace = await directory(workspace, false);
    const expectedParent = await directory(parent, true);
    await vacant(output);

    return async body => {
      let dir, temp, published, written;
      try {
        if (!Buffer.isBuffer(body) || !body.length || body.length > LIMIT) {
          throw new StoreError('Artifact is empty or outside its byte budget.');
        }
        const recheck = async () => {
          if (!same(await directory(workspace, false), expectedWorkspace) ||
              !same(await directory(parent, true), expectedParent)) {
            throw new StoreError('Artifact directory binding changed.');
          }
        };
        await recheck();
        dir = await open(parent, constants.O_RDONLY | constants.O_DIRECTORY | constants.O_NOFOLLOW);
        const held = await dir.stat({bigint:true});
        if (!same(held, expectedParent) || held.uid !== expectedParent.uid || (held.mode & 0o777n) !== 0o700n) {
          throw new StoreError('Artifact directory binding changed.');
        }
        const anchor = '/proc/self/fd/'+dir.fd;
        const target = anchor+'/'+basename(output);
        await vacant(target);
        const scratch = anchor+'/.artifact-'+randomUUID();
        const fd = await open(scratch, 'wx', 0o600);
        temp = scratch;
        try {
          await fd.chmod(0o600);
          await fd.writeFile(body);
          await fd.sync();
          written = await fd.stat({bigint:true});
        } finally { await fd.close(); }
        await recheck();
        try { await link(temp, target); }
        catch (error) { if (error.code === 'EEXIST') throw new StoreError('Artifact output already exists.'); throw error; }
        published = target;
        await dir.sync();
        await recheck();
      } catch (error) {
        if (published && same(await lstat(published,{bigint:true}).catch(() => null), written)) {
          await unlink(published).catch(() => {});
        }
        if (error instanceof StoreError) throw error;
        throw new StoreError('Could not publish the artifact to its selected private directory.');
      } finally {
        try {
          try { if (temp) await unlink(temp); }
          finally { await dir?.close(); }
        } catch {
          throw new StoreError('Could not finish artifact cleanup; inspect the private directory before retrying.');
        }
      }
    };
  } catch (error) {
    if (error instanceof StoreError) throw error;
    throw new StoreError('Could not prepare the selected private artifact directory.');
  }
}
