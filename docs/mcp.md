# Model Context Protocol (MCP)

PyDrime provides an optional, stdio-only MCP server for profile-scoped, read-only Drime
discovery. The server exposes shared Python operation handlers directly. It does not
launch the `pydrime` command for each tool call.

## Install and launch

Install the MCP extra in the environment that runs PyDrime:

```bash
uv pip install 'pydrime[mcp]'
```

For a source checkout, use `uv pip install -e '.[mcp]'`. MCP support is optional;
ordinary PyDrime use does not require the MCP package.

Select a profile when launching the server:

```bash
pydrime --profile agent mcp
```

Configure your MCP host to start that command as a stdio server. The host owns the
server process and its lifetime. PyDrime does not start an HTTP or SSE listener. The
profile may also be selected with `PYDRIME_PROFILE` or made the active default with the
profile commands. See {doc}`cli-reference` for profile management and {doc}`quickstart`
for credential setup.

## Read-only tool allowlist

The server registers only these tools:

| Tool                 | Inputs                                                        | Behavior                                                                                                                 |
| -------------------- | ------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| `drime_capabilities` | None                                                          | Return the active profile's capability and policy summary. This is local metadata and does not make a Drime API request. |
| `drime_list`         | `workspace_id`, `parent_id`, `entry_type`, `page`, `per_page` | List entries in the selected workspace and permitted folder scope. Defaults are page 1 and 50 entries per page.          |
| `drime_search`       | `query`, `workspace_id`, `parent_id`, `page`, `per_page`      | Search entries in the selected workspace and permitted folder scope. A query is required.                                |
| `drime_stat`         | `identifier`, `workspace_id`, `parent_id`                     | Read metadata for an entry identified by its ID, hash, or path.                                                          |

List and search return entry data with pagination metadata. `per_page` is bounded
to 100. The active profile supplies the default workspace and folder scope. A locked
profile rejects a different workspace, and rooted profiles cannot use global-view
operations through these tools. Names and paths are resolved within the permitted scope;
numeric IDs and explicit parents are subject to the same API client policy.

Every request is validated and routed through PyDrime's `OperationRunner`, which checks
the selected profile before making a request. The MCP tool annotations are descriptive
hints only. They are not authorization checks. The host or model cannot turn these
read-only tools into write access by changing annotations or adding a confirmation
argument.

The server does not expose upload, download, restore, sync, share, rename, delete,
trash, workspace administration, or arbitrary local-file access. It does not expose
global workspace discovery or an unscoped file search.

## Profile policy

Use a least-privilege profile pinned to the intended workspace. For example:

```bash
pydrime profile create agent \
  --workspace 123 \
  --root-folder 456 \
  --credential env:PYDRIME_MCP_TOKEN \
  --allow read
pydrime --profile agent mcp
```

Replace the workspace and root IDs with values appropriate for the account. The profile
stores the credential _reference_, not the credential value. `--allow read` creates a
locked profile whose permitted action is read; the server also applies the workspace and
root restrictions for each remote operation. See {doc}`cli-reference` for the profile
options.

`drime_capabilities` reports profile and policy metadata, including the permitted
actions and command capabilities. It does not return the API token or authenticated
account ID. It is a discovery summary, not a way to grant additional MCP tools.

## Credentials and external secret injection

The MCP process uses the credential resolved by the selected PyDrime profile. Provide
the credential through the process environment or PyDrime's existing credential
configuration. For a profile using `env:PYDRIME_MCP_TOKEN`, the MCP host must inject
that variable into the server process environment.

A deployment may use an external secret manager, including VaultConfig, to inject the
environment variable. VaultConfig remains optional and external: PyDrime does not import
it, fetch secrets from it, or require it at runtime. Do not put secret values in profile
files, MCP tool arguments, command-line arguments, checked-in host configuration, or
logs. Configure the host's secret-injection mechanism instead.

## Returned data and redaction

Entry results contain useful metadata such as IDs, names, types, sizes, timestamps,
parent IDs, paths, and workspace IDs. The ordinary provider `hash` field may be included
as an opaque download identifier. It is not a trusted content hash and should be treated
as sensitive entry metadata.

The MCP serializer omits signed URLs, password fields, and raw provider integrity hash
fields. `drime_stat` may include the entry owner's ID and email. API failures are
re-raised with a generic message rather than the raw provider exception, which may
contain request details. Credentials are not included in tool schemas or capability
results. Apply your MCP host's own access controls and log-retention policies to all
returned file metadata.
