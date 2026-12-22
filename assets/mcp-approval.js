'use strict';

const params = new URLSearchParams(location.hash.slice(1));
const enrollment = params.get('enroll');
const management = params.has('manage');
const incomingRequest = params.get('request');
const request = location.hash ? incomingRequest : history.state?.relayRequest;
if (!management) {
  // Keep only the public receipt when reloading or retrying an approval.
  const state = !enrollment && /^[a-f0-9]{12}$/.test(request || '') ? { relayRequest: request } : null;
  history.replaceState(state, '', location.pathname);
}
window.addEventListener('hashchange', () => location.reload());
const instructions = document.getElementById('instructions');
const button = document.getElementById('confirm');
const status = document.getElementById('status');
const error = document.getElementById('error');
const mode = enrollment ? 'enroll' : 'approve';
const input = enrollment ? { enrollment } : { challenge_id: request };
const errors = {
  request_unavailable: 'This request has expired or was already handled. Start a new request in the app.',
  invalid_enrollment: 'This enrollment link is unavailable. Ask the Relay administrator for a fresh link.',
  passkeys_unavailable: 'Passkey approval is unavailable on this Relay host.',
  recovery_required: 'This administrator already has a passkey. Use SSH recovery to replace it.',
  rate_limited: 'Relay is busy. Try again in a few minutes.',
  credential_already_registered: 'This passkey is already registered.',
  account_not_allowed: 'This passkey belongs to an administrator who cannot approve this request.',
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

function decodeBase64url(value) {
  return Uint8Array.from(atob(value.replace(/-/g, '+').replace(/_/g, '/')), char => char.charCodeAt(0));
}

function encodeBase64url(buffer) {
  return btoa(Array.from(new Uint8Array(buffer), byte => String.fromCharCode(byte)).join(''))
    .replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function publicKeyOptions(options, creating = false) {
  if (creating && PublicKeyCredential.parseCreationOptionsFromJSON) {
    return PublicKeyCredential.parseCreationOptionsFromJSON(options);
  }
  if (!creating && PublicKeyCredential.parseRequestOptionsFromJSON) {
    return PublicKeyCredential.parseRequestOptionsFromJSON(options);
  }
  // Relay options use binary challenges, user IDs and credential descriptor IDs.
  const result = { ...options, challenge: decodeBase64url(options.challenge) };
  if (creating) result.user = { ...options.user, id: decodeBase64url(options.user.id) };
  const descriptors = creating ? 'excludeCredentials' : 'allowCredentials';
  if (options[descriptors]) {
    result[descriptors] = options[descriptors].map(entry => ({ ...entry, id: decodeBase64url(entry.id) }));
  }
  return result;
}

function credentialJSON(credential) {
  if (credential.toJSON) return credential.toJSON();
  const response = credential.response;
  const fields = { clientDataJSON: encodeBase64url(response.clientDataJSON) };
  if (response.attestationObject) {
    fields.attestationObject = encodeBase64url(response.attestationObject);
    if (response.getTransports) fields.transports = response.getTransports();
  } else {
    fields.authenticatorData = encodeBase64url(response.authenticatorData);
    fields.signature = encodeBase64url(response.signature);
    if (response.userHandle) fields.userHandle = encodeBase64url(response.userHandle);
  }
  return { id: credential.id, type: credential.type, rawId: encodeBase64url(credential.rawId), response: fields };
}

function passkeyError(error, creating = false) {
  if (error.name !== 'NotAllowedError') return error.message;
  return creating
    ? 'Passkey setup was canceled or timed out. Try again and follow your device’s instructions to save it.'
    : 'No passkey was selected. Try again in the browser and password manager where you saved the Relay passkey, or choose another device when prompted.';
}

function renderGrants(services) {
  const list = document.getElementById('grant-list');
  list.replaceChildren(...services.map(service => {
    const item = document.createElement('li');
    const description = document.createElement('p');
    description.textContent = `${service.label} · ${service.scope} · ${service.active} active · ${service.pending} pending`;
    item.append(description);
    if (service.requests?.length) {
      const requests = document.createElement('ul');
      for (const grant of service.requests) {
        const row = document.createElement('li');
        const detail = document.createElement('p');
        detail.textContent = `Request ${grant.receipt} · ${grant.state}` + (grant.expires_at
          ? ` · Expires ${new Date(grant.expires_at).toLocaleString()}` : '');
        const revoke = document.createElement('button');
        revoke.type = 'button';
        revoke.textContent = grant.state === 'active' ? 'Revoke grant' : 'Cancel request';
        revoke.setAttribute('aria-label', `${revoke.textContent} ${grant.receipt} for ${service.label}`);
        revoke.addEventListener('click', () => manage('revoke', service, grant.receipt));
        row.append(detail, revoke);
        requests.append(row);
      }
      item.append(requests);
    }
    return item;
  }));
  document.getElementById('grants').hidden = false;
}

let managing = false;

async function manage(operation, service, receipt = '') {
  if (managing) return;
  managing = true;
  error.textContent = '';
  status.textContent = service
    ? `Verify your passkey to manage request ${receipt} for ${service.label}.`
    : 'Verify your passkey to review Relay grants.';
  try {
    const initial = await api('manage-options', { operation, service_id: service?.id || '', receipt });
    const credential = await navigator.credentials.get({
      publicKey: publicKeyOptions(initial.options),
    });
    if (!credential) throw new Error('Passkey verification was canceled.');
    const result = await api('manage-complete', { ticket: initial.ticket, credential: credentialJSON(credential) });
    renderGrants(result.services);
    status.textContent = service
      ? `${service.label}: ${result.revoked} sessions revoked and ${result.canceled} requests canceled.`
      : 'Relay grants loaded.';
    status.focus();
    button.hidden = true;
  } catch (err) {
    status.textContent = '';
    error.textContent = passkeyError(err);
  } finally {
    managing = false;
  }
}

async function start() {
  if ([Boolean(enrollment), Boolean(request), management].filter(Boolean).length !== 1) {
    instructions.textContent = 'Open the approval link from your app or use Manage Relay grants.';
    return;
  }
  if (!window.isSecureContext || !window.PublicKeyCredential || !navigator.credentials?.get ||
      (enrollment && !navigator.credentials.create)) {
    instructions.textContent = 'Open this link in a current browser that supports passkeys.';
    return;
  }

  if (management) {
    document.getElementById('manage-link').hidden = true;
    instructions.textContent = 'Verify an administrator passkey to see and revoke Relay grants.';
    button.textContent = 'Review Relay grants';
    button.hidden = false;
    button.addEventListener('click', () => manage('list'));
    return;
  }

  const initial = await api(mode + '-options', input);
  instructions.textContent = enrollment
    ? 'Create a passkey for the Relay administrator account. Your device will ask you to verify.'
    : 'Compare this request ID with the request you started in your app. Approve only if the connector and access below match.';
  if (enrollment) {
    button.textContent = 'Create administrator passkey';
  } else {
    document.getElementById('request').textContent = initial.challenge_id;
    document.getElementById('service').textContent = initial.service;
    document.getElementById('scope').textContent = initial.scope;
    document.getElementById('expires').textContent = initial.expires_at ? new Date(initial.expires_at).toLocaleString() : 'See request in your app';
    document.getElementById('review').hidden = false;
    document.getElementById('phone-help').hidden = false;
  }
  button.hidden = false;
  button.addEventListener('click', async () => {
    if (button.getAttribute('aria-disabled') === 'true') return;
    button.setAttribute('aria-disabled', 'true');
    error.textContent = '';
    status.textContent = 'Waiting for passkey verification…';
    try {
      const credential = enrollment
        ? await navigator.credentials.create({ publicKey: publicKeyOptions(initial.options, true) })
        : await navigator.credentials.get({ publicKey: publicKeyOptions(initial.options) });
      if (!credential) throw new Error('Passkey verification was canceled.');
      await api(mode + '-complete', { ...input, credential: credentialJSON(credential) });
      status.textContent = enrollment
        ? 'Administrator passkey enrolled.'
        : 'Approved. Return to your app to complete the pairing.';
      status.focus();
      button.hidden = true;
    } catch (err) {
      status.textContent = '';
      error.textContent = passkeyError(err, Boolean(enrollment));
      button.removeAttribute('aria-disabled');
    }
  });
}

start().catch(err => {
  instructions.textContent = '';
  error.textContent = err.message;
});
