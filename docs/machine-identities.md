# Machine identities: the other half of the inventory

A manifest answers "what is this agent made of". It does not answer
the question a security review asks next: "what can this agent act
as?" Machine identities are the service accounts, API keys, and MCP
servers an app runs with. They hold the actual permission, they
outnumber the humans on most teams now, and they are usually the
part of the system nobody wrote down.

Since v0.4.0, ai-bom builds that list too, as its own document:

```bash
ai-bom identities ./my-agent-app
ai-bom identities ./my-agent-app --format markdown --output identities.md
ai-bom identities ./my-agent-app --output identities.json
```

In Python:

```python
from ai_bom import scan_identities

inventory = scan_identities("my-agent-app")
print(inventory.counts())
# {'service_account': 1, 'api_key': 3, 'mcp_server': 2, 'other': 0}
print([item.name for item in inventory.owners_missing()])
```

The Markdown form is a plain table, made to paste into a review
ticket or a design doc. The JSON form is the same list, machine
readable. A ready-made pair for the example project lives in
`examples/example-identities.json` and
`examples/example-identities.md`, and
`examples/machine_identities_demo.py` regenerates the idea end to
end on a throwaway project.

## The rule: values are never recorded

An API key appears by variable name only, plus a scope when one is
declared. A service account file contributes its client email and
its project id only. Credential values are not stored, not hashed
into the inventory, and not printed. The env scanner discards a
value on the same line it reads the name. The service account
scanner parses the file for two fields and ignores the private key
field entirely. Tests hold this line with fake secrets that must
never appear in any output form, JSON or Markdown.

If you find a credential value in an inventory this tool produced,
that is a bug. Please open an issue, and rotate the credential
first.

## What it finds, and from where

Sources run in a fixed order, and the first source to name an
identity wins, so attribution is stable:

1. **Declarations.** A `machine_identities` list in
   `identities.json` at the project root, or in `aibom.json` /
   `ai-bom.json`. Each entry names the identity and may declare
   `kind` (`service_account`, `api_key`, `mcp_server`, or `other`),
   `owner`, and `scopes` (a list, or a comma separated string).
   This is the only source that knows an owner or a scope for an
   API key, because nothing else in a repo states them.
2. **Service account files.** A JSON file whose top level says
   `"type": "service_account"`, or whose file name says service
   account. Only `client_email` and `project_id` are taken.
3. **MCP client configs.** Every `mcpServers` entry, with an
   `owner` or `scopes` field when the config entry declares one.
   Most configs declare neither, and the inventory says so by
   leaving both empty rather than guessing.
4. **Env files.** In `.env` style files, variable names ending in
   `_API_KEY`, `_TOKEN`, `_SECRET`, `_ACCESS_KEY`, or
   `_PRIVATE_KEY`. Passwords are deliberately not matched: a
   password variable is a shared secret, not an identity this
   inventory can say anything useful about.

## Owners, and the follow-up list

An identity with no owner is not an error. It is the normal state
of most projects, and it is exactly what a review needs to chase.
`owners_missing()` returns those identities in inventory order, and
the Markdown table leaves their owner cell blank in the same
spirit: the gap is visible, not hidden. Declaring an owner in
`identities.json` is a one line fix per identity.

## How this relates to the manifest

The inventory is a separate document from the manifest, on
purpose. The manifest schema, its component list, and its digests
did not change in v0.4.0, so old manifests verify exactly as
before, and `scan`, `verify`, `diff`, and the CycloneDX export are
untouched by this feature. MCP servers are the overlap: they are
components in the manifest and identities in the inventory,
because both questions are worth asking about them.

## Honest limitations

- **Names are not proof of life.** An entry in `.env.example`
  names a key the app expects, not a key that exists. The
  inventory records that a name was found, in the file it was
  found in, and nothing more.
- **Scopes are only as good as their declaration.** Nothing in an
  env file or an MCP config proves what a key can actually do at
  the provider. A declared scope is what the project claims; the
  provider console is where you check it.
- **Runtime identities leave no file signal.** A key injected by
  a platform at deploy time, or a workload identity the cloud
  assigns, appears only if you declare it in `identities.json`.
  Same rule as the manifest: if it is not in the tree, it is not
  in the list.
- **Rotation and expiry are not tracked.** The inventory has no
  field for when a key was last rotated, because no source in a
  repo states it reliably. That question still belongs to your
  provider and your calendar.
