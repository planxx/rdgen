// Node built-ins only. Keep master key access separate from the build toolchain.
import { createCipheriv, createDecipheriv, hkdfSync, randomBytes } from 'node:crypto';
import { createReadStream, createWriteStream, readFileSync, writeFileSync,
         rmSync, mkdirSync, statSync, appendFileSync, openSync, fstatSync, readSync, closeSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import { join } from 'node:path';
import { pipeline } from 'node:stream/promises';

const env = process.env;
const work = join(env.RUNNER_TEMP, 'rdgen-intel');
const keysPath = join(work, 'job.keys');
const tool = name => join(work, name);
const cipherName = 'aes-256-gcm';
const tagOptions = { authTagLength: 16 };
const domain = purpose => Buffer.from('rdgen/intel/v1/' + env.GITHUB_REPOSITORY.toLowerCase() + '/' + purpose);
const requestAAD = domain('request');
const versions = new Map(Object.entries({
  "1.5.5": "c8fcee54fa301850cbe22190e0c2dc38ba4f67bf",
  "1.5.4": "244a2dc3e66453747902824b618f5a73dfd17d80",
  "1.5.3": "95cca3f661f635b3cc85c04935fe8d96d8f432ef",
  "1.5.1": "23e5bb471a040d62f0a6ad52591fb30784265b73",
  "1.5.0": "fada664df7a294d1d1a9ca3e7cd3637069122f17",
  "master": "51e32937abebe71d2c797188e14c411c8791a03b"
}));
// Only IDs from this checkout can select a runner, artifact, or result key.
// Source preferences (including the name) are never written to a job output.
const outputs = JSON.parse(readFileSync(new URL('./outputs.json', import.meta.url)));
const systems = new Map([
  ['macos','macos-26-intel'], ['macos-arm64','macos-26'],
  ['windows','windows-2022'], ['windows-x86','windows-2022'],
  ['linux','ubuntu-22.04'], ['linux-arm64','ubuntu-22.04-arm'],
  ['android','ubuntu-24.04'], ['android-x64','ubuntu-24.04'], ['android-armv7','ubuntu-24.04'],
]);
function choices(doc) {
  const selected = doc.fields.platform ?? 'macos';
  if (!Object.hasOwn(outputs,selected)) throw Error();
  return Object.keys(outputs[selected]);
}
function plan(doc, platform) {
  if (!choices(doc).includes(platform) || platform === 'windows-msi') throw Error();
  const version = doc.fields.version ?? '1.5.5';
  const ref = versions.get(version);
  if (!ref) throw Error();
  const os = systems.get(platform);
  if (!os) {
    const match = /^(linux(?:-arm64)?)-(rpm|suse|arch|appimage|flatpak)$/.exec(platform);
    if (!match) throw Error();
    const [,source,format] = match;
    // The upstream AppImage builder runs on x86_64 for both targets.
    return {platform,ref,source,format,os:format === 'appimage' ? 'ubuntu-22.04' : systems.get(source)};
  }
  const modern = platform === 'macos-arm64' && !['1.5.0','1.5.1'].includes(version);
  const bridgeId = platform.startsWith('macos') ? platform : doc.fields.platform;
  return {platform, ref, os, bridgeId, flutter:modern ? '3.44.9' : '3.24.5', bridge:modern ? '3.44.9' : '3.22.3'};
}
function resultDomain(target) {
  return domain((target === 'macos' ? 'dmg/' : 'package/' + target + '/') + env.GITHUB_RUN_ID);
}

function requestBytes() {
  const event = JSON.parse(readFileSync(env.GITHUB_EVENT_PATH, 'utf8'));
  const sealed = event.inputs?.encrypted_request;
  if (env.GITHUB_REF !== 'refs/heads/master' || env.GITHUB_EVENT_NAME !== 'workflow_dispatch' ||
      env.RUNNER_DEBUG === '1' || !/^[1-9][0-9]{0,18}$/.test(env.GITHUB_RUN_ID) ||
      typeof sealed !== 'string' || !/^v1\.[A-Za-z0-9_-]+$/.test(sealed)) throw Error();
  const bytes = Buffer.from(sealed.slice(3), 'base64url');
  if (bytes.length !== 32 + 12 + 16384 + 16 || bytes.toString('base64url') !== sealed.slice(3)) throw Error();
  return bytes;
}

function unpack(bytes, key) {
  const dec = createDecipheriv(cipherName, key, bytes.subarray(32, 44), tagOptions);
  dec.setAAD(requestAAD);
  dec.setAuthTag(bytes.subarray(-16));
  const doc = JSON.parse(Buffer.concat([dec.update(bytes.subarray(44, -16)), dec.final()]).toString('utf8'));
  const age = Date.now()/1000 - doc.issued;
  if (!Number.isSafeInteger(doc.issued) || age < -300 || age > 21600) throw Error();
  return doc;
}

function unlock(planning) {
  if (!/^[a-fA-F0-9]{64}$/.test(env.RDGEN_BUILD_KEY || '')) throw Error();
  const master = Buffer.from(env.RDGEN_BUILD_KEY, 'hex');
  delete env.RDGEN_BUILD_KEY;
  const bytes = requestBytes();
  const derive = aad => Buffer.from(hkdfSync('sha256', master, bytes.subarray(0, 32), aad, 32));
  const requestKey = derive(requestAAD);
  const doc = unpack(bytes, requestKey);
  if (planning) {
    const targets = choices(doc).filter(t => t !== 'windows-msi').map(p => plan(doc,p));
    const include = targets.filter(t => !t.source);
    const bridges = include.filter(t => t.platform === t.bridgeId);
    const packages = targets.filter(t => t.source);
    const route = {platform:include[0].platform, ref:include[0].ref, matrix:JSON.stringify({include}),
      bridges:JSON.stringify({include:bridges}), packages:JSON.stringify({include:packages}),
      x64_only:JSON.stringify({include:packages.filter(t => t.source === 'linux')}),
      arm_only:JSON.stringify({include:packages.filter(t => t.source === 'linux-arm64')})};
    for (const [key, value] of Object.entries(route)) appendFileSync(env.GITHUB_OUTPUT, key+'='+value+'\n');
  } else {
    const job = plan(doc,env.RDGEN_TARGET);
    if (job.ref !== env.RDGEN_REF) throw Error();
    const extra = job.source || (job.platform === 'windows' && 'windows-msi');
    const keys = Buffer.concat([requestKey, derive(resultDomain(job.platform)),
      ...(extra ? [derive(resultDomain(extra))] : [])]);
    writeFileSync(keysPath, keys, { mode: 0o600, flag: 'wx' });
    keys.fill(0);
  }
  master.fill(0);
  requestKey.fill(0);
}

async function artwork(art, dir) {
  if (!art) return;
  const url = new URL(art.url);
  if (url.protocol !== 'https:' || url.username || url.password || url.port ||
      url.pathname !== '/build-assets/' || url.search || url.hash ||
      !/^[a-f0-9]{64}$/.test(art.key) || !/^[a-f0-9]{64}$/.test(art.token)) throw Error();
  const r = await fetch(url, {redirect:'error', signal:AbortSignal.timeout(60000),
    headers:{Authorization: 'Bearer '+art.token}});
  if (!r.ok) throw Error();
  const chunks = [];
  let size = 0;
  for await (const chunk of r.body) {
    size += chunk.length;
    if (size > 6000000) throw Error();
    chunks.push(chunk);
  }
  const data = Buffer.concat(chunks);
  const dec = createDecipheriv(cipherName, Buffer.from(art.key,'hex'), data.subarray(0,12), tagOptions);
  dec.setAAD(Buffer.from('rdgen/art/v1'));
  dec.setAuthTag(data.subarray(-16));
  const images = JSON.parse(Buffer.concat([dec.update(data.subarray(12,-16)),dec.final()]).toString());
  for (const [name,b64] of Object.entries(images)) {
    if (!['icon','logo'].includes(name)) throw Error();
    const png = Buffer.from(b64,'base64');
    if (!png.length || png.length > 2097152) throw Error();
    writeFileSync(join(dir,name+'.png'),png,{mode:0o600,flag:'wx'});
  }
}

async function sealImage(source, output, key, resultAAD) {
  const size = statSync(source).size;
  if (size <= 0 || size > 512 * 1024 * 1024) throw Error();
  const nonce = randomBytes(12);
  const enc = createCipheriv(cipherName, key, nonce, tagOptions);
  enc.setAAD(resultAAD);
  writeFileSync(output, nonce, { mode: 0o600, flag: 'wx' });
  await pipeline(createReadStream(source), enc, createWriteStream(output, {flags: 'a'}));
  appendFileSync(output, enc.getAuthTag());
  if (statSync(output).size !== size + 28) throw Error();
}

// Private compiler output can contain customer settings. Only a fixed diagnostic
// label may reach Actions. Linux logs live in the private job directory until exit.
function linuxDiagnostic(tail) {
  const categories = [
    [/No space left on device|ENOSPC/i, 'runner disk space'],
    [/signal: 9|out of memory|Killed signal terminated/i, 'runner memory'],
    [/failed to (?:fetch|download|clone)|could not resolve host|connection timed out|HTTP error/i, 'dependency download'],
    [/lock file .*needs to be updated|requires rustc|rustc .*not supported/i, 'Cargo toolchain or lockfile'],
    [/failed to run custom build command|could not find .*\.pc|pkg.config exited/i, 'native dependency or Rust build script'],
    [/^error\[E\d+\]/m, 'Rust compiler'],
    [/undefined reference|linking with .* failed|ld\.lld: error/i, 'native linker'],
    [/Could NOT find|CMake Error|cmake_minimum_required/i, 'CMake configuration'],
    [/ninja: build stopped|clang: error:/i, 'native compilation'],
    [/Failed to compile application|Target kernel_snapshot|Error: .*\.dart|\.dart:\d+:\d+: Error/i, 'Flutter compiler'],
    [/libdrmtap|staged binary is not a drm/i, 'DRM library build or verification'],
    [/Invalid AppImage|AppImageBuilder|AppRun/i, 'AppImage recipe or runtime'],
    [/flatpak-builder|build-bundle|build-import-bundle|ostree/i, 'Flatpak recipe or repository'],
    [/makepkg|Invalid Arch package|PKGBUILD/i, 'Arch Linux recipe'],
    [/rpmbuild|RPM architecture|RPM content/i, 'RPM recipe'],
    [/dpkg-deb|DEB architecture|DEB metadata/i, 'DEB creation or metadata'],
    [/Wrong ELF|Wrong Linux runner|Unexpected packaging runner/i, 'architecture check'],
    [/FileNotFoundError|Expected one package/i, 'expected tool or file missing'],
  ];
  return categories.find(([pattern]) => pattern.test(tail))?.[1] || 'unclassified build error';
}

function run(cmd, args, input, extra = {}) {
  const diagnose = env.RDGEN_TARGET?.startsWith('linux') && extra.PRIVATE_DIR;
  const path = tool('private/build-output.tmp');
  const fd = diagnose ? openSync(path, 'wx+', 0o600) : null;
  try {
    const result = spawnSync(cmd, args, {
      input, env: { ...env, ...extra }, stdio: ['pipe', fd ?? 'ignore', fd ?? 'ignore'],
    });
    if (result.error || result.status !== 0) {
      if (fd !== null) {
        const size = fstatSync(fd).size;
        const tail = Buffer.alloc(Math.min(size, 128 * 1024));
        readSync(fd, tail, 0, tail.length, size - tail.length);
        stage += ' (' + linuxDiagnostic(tail.toString('utf8')) + ')';
      }
      throw Error();
    }
  } finally {
    if (fd !== null) {
      closeSync(fd);
      rmSync(path, {force:true});
    }
  }
}

let stage = 'authentication (check protected environment key, master branch, 6h expiry and debug mode)';
async function build() {
  const keys = readFileSync(keysPath);
  rmSync(keysPath);
  const doc = unpack(requestBytes(), keys.subarray(0, 32));
  const {platform,ref,source,format} = plan(doc,env.RDGEN_TARGET);
  if (platform !== env.RDGEN_TARGET || ref !== env.RDGEN_REF ||
      keys.length !== (source || platform === 'windows' ? 96 : 64)) throw Error();
  const privateDir = tool('private');
  mkdirSync(privateDir, {mode: 0o700});
  const python = process.platform === 'win32' ? 'python' : 'python3';
  const opts = { APP_NAME: doc.fields.app_name || 'RustDesk', PRIVATE_DIR: privateDir };
  if (source) {
    stage = 'authenticated Linux package input';
    const path = tool('input/installer.enc');
    const size = statSync(path).size;
    if (size <= 28 || size > 512 * 1024 * 1024 + 28) throw Error();
    const data = readFileSync(path);
    const dec = createDecipheriv(cipherName,keys.subarray(64),data.subarray(0,12),tagOptions);
    dec.setAAD(resultDomain(source));
    dec.setAuthTag(data.subarray(-16));
    const plain = Buffer.concat([dec.update(data.subarray(12,-16)),dec.final()]);
    writeFileSync(join(privateDir,'input.deb'),plain,{mode:0o600,flag:'wx'});
    plain.fill(0);
    stage = 'Linux ' + format + ' packaging and verification';
    run(python, ['-I', tool('linux.py'), source, format], undefined, opts);
    stage = 'Linux package encryption';
    await sealImage(join(privateDir,'client.bin'),tool('installer.enc'),keys.subarray(32,64),resultDomain(platform));
    keys.fill(0);
    return;
  }
  stage = 'encrypted brand images';
  await artwork(doc.art,privateDir);
  stage = 'client configuration';
  const profile = platform.startsWith('macos') ? platform : doc.fields.platform;
  run(python, ['-I', tool('client.py')], JSON.stringify({...doc.fields, platform:profile}));
  stage = 'RustDesk compilation';
  console.log('Building client. Detailed compiler output stays off the public log.');
  let filename = 'client.bin';
  if (platform.startsWith('macos')) {
    const args = ['build.py', '--flutter', '--hwcodec', '--unix-file-copy-paste'];
    if (platform === 'macos-arm64') args.push('--screencapturekit');
    run(python, args);
    stage = 'architecture check, ad-hoc signing or disk image verification';
    run('/bin/bash', [tool('package.sh')], undefined, opts);
    filename = 'client.dmg';
  } else {
    stage = 'native compilation and installer verification';
    run(python,['-I',tool('portable.py'),platform],undefined,opts);
  }
  stage = 'installer encryption';
  await sealImage(join(privateDir, filename), tool('installer.enc'), keys.subarray(32,64),resultDomain(platform));
  if (platform === 'windows') {
    if (env.GITHUB_OUTPUT) appendFileSync(env.GITHUB_OUTPUT, "primary=ready\n");
    stage = 'Windows MSI packaging and verification';
    run(python,['-I',tool('portable.py'),'windows-msi'],undefined,opts);
    mkdirSync(tool('msi'),{mode:0o700});
    await sealImage(join(privateDir,'client.msi'),tool('msi/installer.enc'),keys.subarray(64),resultDomain('windows-msi'));
  }
  keys.fill(0);
}

try {
  process.umask(0o077);
  if (process.argv[2] === 'plan') unlock(true);
  else if (process.argv[2] === 'unlock') unlock(false);
  else if (process.argv[2] === 'build' && !env.RDGEN_BUILD_KEY) await build();
  else throw Error();
} catch {
  console.error('::error::RDGen job stopped at ' + stage + '. No plaintext fallback.');
  process.exitCode = 1;
} finally {
  if (process.argv[2] === 'build') rmSync(tool('private'), { recursive: true, force: true });
}
