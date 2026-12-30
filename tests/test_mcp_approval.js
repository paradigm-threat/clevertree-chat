'use strict';

const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = readFileSync(join(__dirname, '../assets/mcp-approval.js'), 'utf8');
const keyBytes = Uint8Array.of(251, 255);
const credentialId = '-_8';
const challenge = 'AQID';
const request = '0123456789ab';

function page(hash, options, credential, savedState = null, pathname = '/mcp/approve') {
  const elements = new Map();
  const calls = [];
  const submissions = [];
  const getElementById = id => {
    if (!elements.has(id)) {
      const attributes = new Map();
      elements.set(id, {
        textContent: '',
        hidden: true,
        setAttribute: (name, value) => attributes.set(name, value),
        getAttribute: name => attributes.get(name),
        removeAttribute: name => attributes.delete(name),
        addEventListener(name, listener) { this[name] = listener; },
        focus() { this.focused = true; },
      });
    }
    return elements.get(id);
  };
  function PublicKeyCredential() {}
  const history = { state: savedState, replaceState(state) { this.state = state; } };
  const context = {
    location: { hash, pathname, search: '' },
    history,
    window: { PublicKeyCredential, isSecureContext: true, addEventListener() {} },
    document: { getElementById },
    PublicKeyCredential, URLSearchParams, atob, btoa,
    navigator: { credentials: {
      create: async ({ publicKey }) => { calls.push(['create', publicKey]); return credential; },
      get: async ({ publicKey }) => {
        calls.push(['get', publicKey]);
        if (credential instanceof Error) throw credential;
        return credential;
      },
    } },
    fetch: async (url, { body }) => {
      submissions.push({ url, body: JSON.parse(body) });
      return { ok: true, json: async () => ({
        ok: true, options, challenge_id: request, service: 'Music import', scope: 'Import audio',
      }) };
    },
  };
  return { ready: vm.runInNewContext(source, context), getElementById, calls, submissions, history };
}

test('enrolls when the browser supports WebAuthn without its JSON helpers', async () => {
  const fixture = page('#enroll=fixture', {
    challenge, user: { name: 'fixture-admin', id: credentialId },
    authenticatorSelection: { residentKey: 'required', userVerification: 'required' },
  }, {
    id: credentialId, rawId: keyBytes.buffer, type: 'public-key',
    response: { clientDataJSON: keyBytes.buffer, attestationObject: keyBytes.buffer, getTransports: () => ['internal'] },
  });
  await fixture.ready;
  await fixture.getElementById('confirm').click();
  const [[method, options]] = fixture.calls;
  assert.equal(method, 'create');
  assert.equal(fixture.history.state, null);
  assert.deepEqual([...options.challenge], [1, 2, 3]);
  assert.deepEqual([...options.user.id], [...keyBytes]);
  assert.equal(options.authenticatorSelection.userVerification, 'required');
  assert.equal(fixture.submissions.at(-1).url, '/mcp/passkey/enroll-complete');
  assert.equal(fixture.submissions.at(-1).body.credential.response.attestationObject, credentialId);
  assert.equal(fixture.getElementById('status').focused, true);
});

test('approves a discoverable passkey and submits its user handle on older browsers', async () => {
  const fixture = page('#request=' + request, {
    challenge, rpId: 'localhost', allowCredentials: [], userVerification: 'required',
  }, {
    id: credentialId, rawId: keyBytes.buffer, type: 'public-key',
    response: {
      clientDataJSON: keyBytes.buffer, authenticatorData: keyBytes.buffer,
      signature: keyBytes.buffer, userHandle: keyBytes.buffer,
    },
  });
  await fixture.ready;
  assert.equal(fixture.getElementById('request').textContent, request);
  assert.equal(fixture.getElementById('phone-help').hidden, false);
  assert.equal(fixture.history.state.relayRequest, request);
  await fixture.getElementById('confirm').click();
  const [[method, options]] = fixture.calls;
  assert.equal(method, 'get');
  assert.equal(options.allowCredentials.length, 0);
  assert.equal(options.userVerification, 'required');
  assert.deepEqual(fixture.submissions.at(-1), {
    url: '/mcp/passkey/approve-complete',
    body: {
      challenge_id: request,
      credential: {
        id: credentialId, rawId: credentialId, type: 'public-key',
        response: { clientDataJSON: credentialId, authenticatorData: credentialId, signature: credentialId, userHandle: credentialId },
      },
    },
  });
});

test('explains a missing or canceled passkey and leaves the approval retryable', async () => {
  const unavailable = new Error('The operation timed out or was not allowed');
  unavailable.name = 'NotAllowedError';
  const fixture = page('#request=' + request, { challenge }, unavailable);
  await fixture.ready;
  const confirm = fixture.getElementById('confirm');
  await confirm.click();
  assert.match(fixture.getElementById('error').textContent, /api\.clevertree\.chat/);
  assert.equal(confirm.getAttribute('aria-disabled'), undefined);
  assert.equal(fixture.submissions.length, 1);
});


test('reloads an approval from its public receipt after removing the URL fragment', async () => {
  const initial = page('#request=' + request, { challenge });
  await initial.ready;
  assert.deepEqual(Object.keys(initial.history.state), ['relayRequest']);
  const reloaded = page('', { challenge }, null, initial.history.state);
  await reloaded.ready;
  assert.equal(reloaded.getElementById('confirm').hidden, false);
  assert.deepEqual(reloaded.submissions[0], {
    url: '/mcp/passkey/approve-options', body: { challenge_id: request },
  });
});
