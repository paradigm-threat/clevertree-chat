# Relay account connections

The Relay issuer can list remote MCP providers approved for an account. It uses the existing Storage session and validates the account against the current Storage catalog on each request.

Set `RELAY_REMOTE_MCP_CATALOG_PATH` on the issuer to an operator-managed JSON file. The tool is available when the Storage service and a valid provider catalog are present. Use `list_remote_mcp_providers` with an empty object and the account’s Storage bearer. Results include only that account’s providers and approved tool names.

```json
{
  "schema": "relay.remote-mcp.v1",
  "providers": {
    "gitlab": {
      "endpoint": "https://gitlab.com/api/v4/mcp",
      "accounts": {"example-account": ["get_project", "list_repository_tree"]}
    },
    "custom-provider": {
      "endpoint": "https://tools.example.com/mcp",
      "accounts": {"example-account": ["lookup"]}
    }
  }
}
```

Catalog entries contain policy only. The `gitlab` ID is reserved for the official GitLab.com MCP endpoint. Other IDs require a reviewed HTTPS endpoint and an explicit per-account tool list. Removing an approval takes effect on the next request.

Provider discovery is the first step. OAuth authorization, server-side credential storage, outbound policy enforcement, and tool execution still need integration. Provider discovery makes no outbound requests.

## Request a custom endpoint

Call `request_remote_mcp_provider` with the same scoped Relay session and the endpoint URL. This writes a private review request under the issuer’s MCP auth state in `remote-connection-requests/<account>/`. Requests do not connect to their destinations and repeated requests for the same account and endpoint return the same receipt.

An operator can review the request and grant that account access by adding a provider and explicit tools to the catalog. The policy takes effect on the next discovery or request call. Remove the processed request from the private review directory after recording a decision so the account can submit further requests.
