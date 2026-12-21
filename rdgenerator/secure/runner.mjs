// Node built-ins only. Keep master key access separate from the build toolchain.
import { createCipheriv, createDecipheriv, hkdfSync, randomBytes } from 'node:crypto';
import { createReadStream, createWriteStream, readFileSync, writeFileSync,
         rmSync, mkdirSync, statSync, appendFileSync } from 'node:fs';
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
const resultAAD = domain('dmg/' + env.GITHUB_RUN_ID);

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
  return doc.fields;
}

function unlock() {
  if (!/^[a-fA-F0-9]{64}$/.test(env.RDGEN_BUILD_KEY || '')) throw Error();
  const master = Buffer.from(env.RDGEN_BUILD_KEY, 'hex');
  delete env.RDGEN_BUILD_KEY;
  const bytes = requestBytes();
  const derive = aad => Buffer.from(hkdfSync('sha256', master, bytes.subarray(0, 32), aad, 32));
  const keys = Buffer.concat([derive(requestAAD), derive(resultAAD)]);
  master.fill(0);
  unpack(bytes, keys.subarray(0, 32));
  writeFileSync(keysPath, keys, { mode: 0o600, flag: 'wx' });
  keys.fill(0);
}

async function sealImage(source, output, key) {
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

// Never print the decrypted fields, tool output, paths derived from the app name,
// or a child process exception. Public logs only carry fixed stage names.
function run(cmd, args, input, extra = {}) {
  const result = spawnSync(cmd, args, {
    input, env: { ...env, ...extra }, stdio: ['pipe', 'ignore', 'ignore'],
  });
  if (result.error || result.status !== 0) throw Error();
}

let stage = 'authentication (check protected environment key, master branch, 6h expiry and debug mode)';
async function build() {
  const keys = readFileSync(keysPath);
  rmSync(keysPath);
  if (keys.length !== 64) throw Error();
  const fields = unpack(requestBytes(), keys.subarray(0, 32));
  stage = 'client configuration';
  run('python3', ['-I', tool('client.py')], JSON.stringify(fields));
  const privateDir = tool('private');
  mkdirSync(privateDir, {mode: 0o700});
  const opts = { APP_NAME: fields.app_name, PRIVATE_DIR: privateDir };
  stage = 'RustDesk compilation';
  console.log('Building the configured Intel client. Detailed compiler output stays off the public log.');
  run('python3', ['build.py', '--flutter', '--hwcodec', '--unix-file-copy-paste']);
  stage = 'architecture check, ad-hoc signing or disk image verification';
  run('/bin/bash', [tool('package.sh')], undefined, opts);
  stage = 'installer encryption';
  await sealImage(join(privateDir, 'client.dmg'), tool('installer.dmg.enc'), keys.subarray(32));
  keys.fill(0);
}

try {
  process.umask(0o077);
  if (process.argv[2] === 'unlock') unlock();
  else if (process.argv[2] === 'build' && !env.RDGEN_BUILD_KEY) await build();
  else throw Error();
} catch {
  console.error('::error::Secure Intel job stopped at ' + stage + '. No plaintext fallback.');
  process.exitCode = 1;
} finally {
  if (process.argv[2] === 'build') rmSync(tool('private'), { recursive: true, force: true });
}
