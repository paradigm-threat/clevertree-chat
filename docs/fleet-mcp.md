# Relay Fleet in Inbox

Inbox reads Fleet without signing in. `fleet_snapshot` supplies nodes, `fleet_services` supplies probes, and `mesh_log` supplies the read-only IRC cache. The public `fleet_actions` view returns a sanitized compatibility summary and read-only recommendations. Clients can render healthy sections independently. An unavailable Relay Ops upstream returns `available: false` from `fleet_actions`.

To offer Inbox resync on an issuer, set `RELAY_FLEET_RESYNC_NODES` to a whitespace-separated list of approved fully qualified node names. Leave it unset until you have selected those targets. Users request the `clevertree-fleet` service and approve using the existing Relay passkey or authenticator. The account needs `fleet.manage` in the permissions catalog.

That grant can call `fleet_resync_node` for one explicit approved name. It cannot use the broader `irc_resync` tool or other write tools. The issuer records acceptance and a private receipt in its MCP auth state under `fleet-resync/`. Approval to resync is independent of Inbox mail access.

Verify `tools/list` and the four public reads without a bearer after deployment. Verify resync against a staging fixture before enabling the production node list. A resync receipt confirms Relay accepted the request. Check the target’s Fleet state for convergence.
