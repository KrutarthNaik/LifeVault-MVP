import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {webcrypto} from 'node:crypto';
import ts from 'typescript';

const vectors = JSON.parse(await readFile(new URL('../../test-vectors/encryption_vectors.json', import.meta.url), 'utf8'));
const fromHex = (value) => Uint8Array.from(Buffer.from(value, 'hex'));
const toHex = (value) => Buffer.from(value).toString('hex');
const setCrypto = (value) => Object.defineProperty(globalThis, 'crypto', {value, configurable: true, writable: true});

let productionApi;
async function loadProductionApi() {
  if (productionApi) return productionApi;
  let source = await readFile(new URL('../src/api.ts', import.meta.url), 'utf8');
  source = source.replace("import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api/v1'", "'http://test/api/v1'");
  const compiled = ts.transpileModule(source, {
    compilerOptions: {module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022},
  }).outputText;
  productionApi = (await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`)).api;
  return productionApi;
}

test('web AES-GCM matches the shared mobile nonce || ciphertext || tag vector', async () => {
  setCrypto({
    subtle: webcrypto.subtle,
    getRandomValues(bytes) {
      bytes.set(fromHex(vectors.file_aes_gcm.nonce_hex));
      return bytes;
    },
  });
  const api = await loadProductionApi();
  const vector = vectors.file_aes_gcm;
  const file = new File([vector.plaintext_utf8], 'synthetic.txt');
  const encrypted = await api.encryptFile(file, [...fromHex(vector.key_hex)]);
  assert.equal(toHex(encrypted.bytes), vector.framed_hex);
  assert.equal(encrypted.sha256, vector.plaintext_sha256);

  const key = await webcrypto.subtle.importKey('raw', fromHex(vector.key_hex), 'AES-GCM', false, ['decrypt']);
  const plaintext = await webcrypto.subtle.decrypt({name: 'AES-GCM', iv: fromHex(vector.nonce_hex)}, key,
    fromHex(vector.framed_hex).slice(12));
  assert.equal(Buffer.from(plaintext).toString('utf8'), vector.plaintext_utf8);
  await assert.rejects(webcrypto.subtle.decrypt(
    {name: 'AES-GCM', iv: fromHex(vector.nonce_hex)},
    await webcrypto.subtle.importKey('raw', new Uint8Array(32).fill(9), 'AES-GCM', false, ['decrypt']),
    fromHex(vector.framed_hex).slice(12),
  ));
  const tampered = fromHex(vector.framed_hex).slice(12);
  tampered[0] ^= 1;
  await assert.rejects(webcrypto.subtle.decrypt({name: 'AES-GCM', iv: fromHex(vector.nonce_hex)}, key, tampered));
  const wrongNonce = fromHex(vector.nonce_hex);
  wrongNonce[0] ^= 1;
  await assert.rejects(webcrypto.subtle.decrypt({name: 'AES-GCM', iv: wrongNonce}, key, fromHex(vector.framed_hex).slice(12)));
  await assert.rejects(webcrypto.subtle.decrypt({name: 'AES-GCM', iv: fromHex(vector.nonce_hex)}, key,
    fromHex(vector.framed_hex).slice(12, -1)));
  await assert.rejects(webcrypto.subtle.decrypt({name: 'AES-GCM', iv: fromHex(vector.nonce_hex).slice(1)}, key,
    fromHex(vector.framed_hex).slice(12)));
});

test('web vault unlock parses both serialized envelope variants in the shared vector', async () => {
  setCrypto(webcrypto);
  const api = await loadProductionApi();
  const envelope = vectors.vault_envelope_v1;
  const common = {salt: envelope.web.salt, key_fingerprint: envelope.fingerprint_sha256};
  assert.deepEqual(await api.unlockVaultEnvelope(envelope.passphrase, {...common, envelope: envelope.web.envelope}),
    [...fromHex(vectors.file_aes_gcm.key_hex)]);
  assert.deepEqual(await api.unlockVaultEnvelope(envelope.passphrase, {...common, salt: envelope.mobile.salt, envelope: envelope.mobile.envelope}),
    [...fromHex(vectors.file_aes_gcm.key_hex)]);
  await assert.rejects(api.unlockVaultEnvelope('wrong-vector-passphrase', {...common, envelope: envelope.web.envelope}));
});

test('actual web restore validates encrypted size before decrypting and restores valid AES-GCM payload', async () => {
  setCrypto(webcrypto);
  const api = await loadProductionApi();
  const vector = vectors.file_aes_gcm;
  const encrypted = fromHex(vector.framed_hex);
  globalThis.fetch = async () => new Response(encrypted, {status: 200});
  const item = {
    id: 7, client_encrypted: true, size_bytes: encrypted.length,
    sha256: vector.plaintext_sha256, content_type: 'text/plain',
  };
  const restored = await api.restoreBytes('test-token', item, [...fromHex(vector.key_hex)]);
  assert.equal(Buffer.from(restored.bytes).toString('utf8'), vector.plaintext_utf8);
  assert.equal(encrypted.length - vector.plaintext_utf8.length, 28);
  assert.equal(restored.sha256, vector.plaintext_sha256);
});

test('encrypted restore rejects wrong payload size, key, authentication tag and plaintext digest', async () => {
  setCrypto(webcrypto);
  const api = await loadProductionApi();
  const vector = vectors.file_aes_gcm;
  const encrypted = fromHex(vector.framed_hex);
  const item = {
    id: 8, client_encrypted: true, size_bytes: encrypted.length,
    sha256: vector.plaintext_sha256, content_type: 'text/plain',
  };
  globalThis.fetch = async () => new Response(encrypted, {status: 200});
  await assert.rejects(api.restoreBytes('test-token', {...item, size_bytes: encrypted.length + 1}, [...fromHex(vector.key_hex)]),
    /Downloaded encrypted backup size/);
  globalThis.fetch = async () => new Response(encrypted.slice(0, -1), {status: 200});
  await assert.rejects(api.restoreBytes('test-token', item, [...fromHex(vector.key_hex)]),
    /Downloaded encrypted backup size/);
  globalThis.fetch = async () => new Response(encrypted, {status: 200});
  await assert.rejects(api.restoreBytes('test-token', item, [...new Uint8Array(32).fill(9)]));

  const tampered = Uint8Array.from(encrypted);
  tampered[tampered.length - 1] ^= 1;
  globalThis.fetch = async () => new Response(tampered, {status: 200});
  await assert.rejects(api.restoreBytes('test-token', item, [...fromHex(vector.key_hex)]));

  globalThis.fetch = async () => new Response(encrypted, {status: 200});
  await assert.rejects(api.restoreBytes('test-token', {...item, sha256: '0'.repeat(64)}, [...fromHex(vector.key_hex)]),
    /Restored file checksum/);
});

test('legacy plaintext restore retains its existing size and digest validation', async () => {
  setCrypto(webcrypto);
  const api = await loadProductionApi();
  const plaintext = new TextEncoder().encode('legacy synthetic plaintext');
  const digest = Buffer.from(await webcrypto.subtle.digest('SHA-256', plaintext)).toString('hex');
  globalThis.fetch = async () => new Response(plaintext, {status: 200});
  const item = {id: 9, client_encrypted: false, size_bytes: plaintext.length, sha256: digest, content_type: 'text/plain'};
  const restored = await api.restoreBytes('test-token', item);
  assert.deepEqual([...restored.bytes], [...plaintext]);
  await assert.rejects(api.restoreBytes('test-token', {...item, size_bytes: plaintext.length + 1}),
    /Restored file size does not match/);
});
