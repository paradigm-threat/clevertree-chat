'use strict';

const params = new URLSearchParams(location.hash.slice(1));
history.replaceState(null, '', location.pathname);
window.addEventListener('hashchange', () => location.reload());
const enrollment = params.get('enroll');
const request = params.get('request');
const instructions = document.getElementById('instructions');
const button = document.getElementById('confirm');
const status = document.getElementById('status');
const error = document.getElementById('error');
const mode = enrollment ? 'enroll' : 'approve';
const input = enrollment ? { enrollment } : { challenge_id: request };
const errors = {
  request_unavailable: 'This request has expired or was already handled. Ask Grokbot for a new request.',
  invalid_enrollment: 'This enrollment link is unavailable. Ask the Relay administrator for a fresh link.',
  passkeys_unavailable: 'Passkey approval is unavailable on this Relay host.',
  credential_already_registered: 'This passkey is already registered.',
  invalid_credential: 'The passkey could not be verified. Use an enrolled Relay administrator passkey and try again.',
};

async function api(action, fields) {
  const response = await fetch('/mcp/passkey/' + action, {
    method: 'POST',
    credentials: 'same-origin',
    cache: 'no-store',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(fields),
  });
  const payload = await response.json();
  if (!response.ok || !payload.ok) {
    throw new Error(errors[payload.error] || 'Relay could not complete the request. Try again.');
  }
  return payload;
}

async function start() {
  if (Boolean(enrollment) === Boolean(request)) {
    instructions.textContent = 'Open a Relay approval link from your own Grokbot request or an enrollment link from your administrator.';
    return;
  }
  if (
    !window.PublicKeyCredential || !navigator.credentials ||
    (enrollment ? !PublicKeyCredential.parseCreationOptionsFromJSON : !PublicKeyCredential.parseRequestOptionsFromJSON) ||
    !PublicKeyCredential.prototype.toJSON
  ) {
    instructions.textContent = 'Open this link in a current browser that supports passkeys.';
    return;
  }

  const initial = await api(mode + '-options', input);
  instructions.textContent = enrollment
    ? 'Create a passkey for the Relay administrator account. Your device will ask you to verify.'
    : 'Compare this request ID with the request you started in Grokbot. Approve only if the connector and access below match.';
  if (enrollment) {
    button.textContent = 'Create administrator passkey';
  } else {
    document.getElementById('request').textContent = initial.challenge_id;
    document.getElementById('service').textContent = initial.service;
    document.getElementById('scope').textContent = initial.scope;
    document.getElementById('review').hidden = false;
  }
  button.hidden = false;
  button.addEventListener('click', async () => {
    if (button.getAttribute('aria-disabled') === 'true') return;
    button.setAttribute('aria-disabled', 'true');
    error.textContent = '';
    status.textContent = 'Waiting for passkey verification…';
    try {
      const credential = enrollment
        ? await navigator.credentials.create({ publicKey: PublicKeyCredential.parseCreationOptionsFromJSON(initial.options) })
        : await navigator.credentials.get({ publicKey: PublicKeyCredential.parseRequestOptionsFromJSON(initial.options) });
      if (!credential) throw new Error('Passkey verification was canceled.');
      await api(mode + '-complete', { ...input, credential: credential.toJSON() });
      status.textContent = enrollment
        ? 'Administrator passkey enrolled.'
        : 'Approved. Return to Grokbot to complete the pairing.';
      status.focus();
      button.hidden = true;
    } catch (err) {
      status.textContent = '';
      error.textContent = err.name === 'NotAllowedError' ? 'Passkey verification was canceled or timed out. Try again.' : err.message;
      button.removeAttribute('aria-disabled');
    }
  });
}

start().catch(err => {
  instructions.textContent = '';
  error.textContent = err.message;
});
