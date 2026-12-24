'use strict';

const pathMatch = location.pathname.match(/^\/(?:mcp\/)?approve\/([a-f0-9]{12})\/?$/);
const params = new URLSearchParams(location.hash.slice(1));
const query = new URLSearchParams(location.search);
if (!params.has('manage')) history.replaceState(null, '', location.pathname + location.search);
window.addEventListener('hashchange', () => location.reload());
const enrollment = params.get('enroll');
const request = pathMatch?.[1] || params.get('request') || query.get('request') || '';
const management = params.has('manage');
const instructions = document.getElementById('instructions');
const button = document.getElementById('confirm');
const status = document.getElementById('status');
const error = document.getElementById('error');
const form = document.getElementById('request-form');
const mode = enrollment ? 'enroll' : 'approve';
const input = enrollment ? { enrollment } : { challenge_id: request };
const errors = {
  request_unavailable: 'This request has expired or was already handled. Start a new request in the app.',
  invalid_enrollment: 'This enrollment link is unavailable. Ask the Relay administrator for a fresh link.',
  passkeys_unavailable: 'Passkey approval is unavailable on this Relay host.',
  recovery_required: 'This administrator passkey could not be replaced from this page. Use a fresh enrollment link.',
  rate_limited: 'Relay is busy. Try again in a few minutes.',
  credential_already_registered: 'This passkey is already registered.',
  account_not_allowed: 'This passkey belongs to an administrator who cannot approve this request.',
  invalid_credential: 'The passkey could not be verified. Use an enrolled Relay administrator passkey and try again.',
};

function bytes(value) {
  const padded = value.replace(/-/g, '+').replace(/_/g, '/') + '==='.slice((value.length + 3) % 4);
  return Uint8Array.from(atob(padded), char => char.charCodeAt(0));
}

function creationOptions(options) {
  if (window.PublicKeyCredential?.parseCreationOptionsFromJSON) {
    return PublicKeyCredential.parseCreationOptionsFromJSON(options);
  }
  return {
    ...options,
    challenge: bytes(options.challenge),
    user: { ...options.user, id: bytes(options.user.id) },
    excludeCredentials: (options.excludeCredentials || []).map(item => ({ ...item, id: bytes(item.id) })),
  };
}

function requestOptions(options) {
  if (window.PublicKeyCredential?.parseRequestOptionsFromJSON) {
    return PublicKeyCredential.parseRequestOptionsFromJSON(options);
  }
  return {
    ...options,
    challenge: bytes(options.challenge),
    allowCredentials: (options.allowCredentials || []).map(item => ({ ...item, id: bytes(item.id) })),
  };
}

function credentialJSON(credential) {
  if (typeof credential.toJSON === 'function') return credential.toJSON();
  const response = credential.response;
  const json = {
    id: credential.id,
    rawId: credential.id,
    type: credential.type,
    response: {
      clientDataJSON: btoa(String.fromCharCode(...new Uint8Array(response.clientDataJSON))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, ''),
    },
  };
  if (response.attestationObject) {
    json.response.attestationObject = btoa(String.fromCharCode(...new Uint8Array(response.attestationObject))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '');
    json.response.transports = typeof response.getTransports === 'function' ? response.getTransports() : [];
  } else {
    json.response.authenticatorData = btoa(String.fromCharCode(...new Uint8Array(response.authenticatorData))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '');
    json.response.signature = btoa(String.fromCharCode(...new Uint8Array(response.signature))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '');
    if (response.userHandle) {
      json.response.userHandle = btoa(String.fromCharCode(...new Uint8Array(response.userHandle))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '');
    }
  }
  return json;
}

function passkeyFailure(err) {
  if (err?.name === 'NotAllowedError') {
    return 'No Relay passkey is available in this browser for api.clevertree.chat, or the prompt was canceled. Use the Mac or device that holds the enrolled passkey, or open this page in Safari or Chrome.';
  }
  return err.message;
}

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
    const credential = await navigator.credentials.get({ publicKey: requestOptions(initial.options) });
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
    error.textContent = passkeyFailure(err);
  } finally {
    managing = false;
  }
}

async function start() {
  const chosen = [Boolean(enrollment), Boolean(request), management].filter(Boolean).length;
  if (chosen === 0) {
    instructions.textContent = 'Enter the request ID shown in Inbox, then approve with the enrolled Relay passkey.';
    form.hidden = false;
    form.addEventListener('submit', event => {
      event.preventDefault();
      const id = document.getElementById('request-id').value.trim();
      if (/^[a-f0-9]{12}$/.test(id)) location.assign('/approve/' + id);
    });
    return;
  }
  if (chosen !== 1) {
    instructions.textContent = 'Open the approval link from your app or use Manage Relay grants.';
    return;
  }
  if (!window.PublicKeyCredential || !navigator.credentials) {
    instructions.textContent = 'Open this link in Safari or Chrome on the device that holds the Relay passkey.';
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
  }
  button.hidden = false;
  button.addEventListener('click', async () => {
    if (button.getAttribute('aria-disabled') === 'true') return;
    button.setAttribute('aria-disabled', 'true');
    error.textContent = '';
    status.textContent = 'Waiting for passkey verification…';
    try {
      const credential = enrollment
        ? await navigator.credentials.create({ publicKey: creationOptions(initial.options) })
        : await navigator.credentials.get({ publicKey: requestOptions(initial.options) });
      if (!credential) throw new Error('Passkey verification was canceled.');
      await api(mode + '-complete', { ...input, credential: credentialJSON(credential) });
      status.textContent = enrollment
        ? 'Administrator passkey enrolled.'
        : 'Approved. Return to your app to complete the pairing.';
      status.focus();
      button.hidden = true;
    } catch (err) {
      status.textContent = '';
      error.textContent = passkeyFailure(err);
      button.removeAttribute('aria-disabled');
    }
  });
}

start().catch(err => {
  instructions.textContent = '';
  error.textContent = err.message;
});
