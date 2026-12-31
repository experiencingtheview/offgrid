# Agent mailbox

`offgrid mailbox` is a Tinstring-style offline mailbox for local agents. It
lets agents exchange short messages without a cloud service, account, API key,
telemetry or hidden network call. All state stays under `.offgrid/mailbox/`
on your own computer.

## What it promises

- **Local only.** There is no cloud, account, telemetry, internet upload or
  network socket in this tool. The LAN and Meshtastic transports are file
  spools or injected bridges that a local bridge can drive later. No real
  radio hardware or LAN link has been tested or is claimed.
- **Default-off owner grants.** No agent can send or receive mail until the
  owner creates an explicit grant with `--consent`. A grant names the sender,
  the recipient, the allowed channels (`lan`, `meshtastic`) and the allowed
  scopes (`send`, `receive`, `handoff`). Grants are off by default.
- **Revocable.** `grant-revoke` marks a grant revoked immediately. New sends
  are refused, queued outgoing mail is marked `blocked_revoked` and is not
  sent later, and later receipt of already-queued mail is refused. Revocation
  does not delete or recall mail that was already delivered; it stays in the
  recipient inbox.
- **Store-and-forward.** If a transport is offline, `send` saves the message
  in the local outbox. `flush` tries again when the transport returns. This
  works separately for the LAN and Meshtastic spools. It is not a guarantee
  of delivery.
- **Tier hand-up and hand-down.** A node has a tier: `phone`, `hub` or
  `server`. A queued or delivered message can be handed one step up or down
  with `hand-up` or `hand-down`, which changes its tier and channel and
  records the handoff in the message and the audit log. Handoff needs an
  active grant with the `handoff` scope. Hand-up must go to a higher tier and
  hand-down must go to a lower tier. Handoff is local message metadata only:
  it does not move the message to another node, start a higher-tier service or
  change this node's tier.
- **Local audit log.** Every state-changing mailbox action and recorded
  refusal adds a hash-chained entry to `.offgrid/mailbox/audit.jsonl`. `audit`
  shows recent entries and `audit-verify` checks the sequence and hashes. The
  log is local and tamper-evident, not tamper-proof against the owner of the
  machine; truncating the tail is not detected without an external anchor.

## Quick start

```console
offgrid mailbox configure "Phone mailbox" --tier phone
offgrid mailbox agent-add alice --label "Scout agent"
offgrid mailbox agent-add bob --label "Helper agent"
offgrid mailbox grant alice bob --channels lan,meshtastic --scopes send,receive --consent
offgrid mailbox send alice bob --subject "Water check" --body "Check the north tank." --channel lan
offgrid mailbox inbox
offgrid mailbox outbox
offgrid mailbox status
offgrid mailbox audit-verify
```

When both agents are on the same node, `send` delivers straight to the local
inbox. For two separate nodes, both owners grant each other explicitly and
point both mailboxes at the same spool file with `--lan-path` or
`--meshtastic-path`:

```console
# Sender node
offgrid mailbox configure "Sender phone" --tier phone --workspace ./sender
offgrid mailbox agent-add alice --workspace ./sender
offgrid mailbox grant alice bob --channels lan --scopes send,receive --consent --workspace ./sender
offgrid mailbox send alice bob --subject "Water check" --body "Check the north tank." --channel lan --lan-path ./shared-lan.jsonl --workspace ./sender

# Receiver node
offgrid mailbox configure "Receiver hub" --tier hub --workspace ./receiver
offgrid mailbox agent-add bob --workspace ./receiver
offgrid mailbox grant alice bob --channels lan --scopes send,receive --consent --workspace ./receiver
offgrid mailbox receive --channel lan --lan-path ./shared-lan.jsonl --workspace ./receiver
```

Each node has its own default-off owner policy: the sender node needs a
`send` grant and the receiver node needs a `receive` grant. Revoking the
receiver's grant refuses later receipt even if the sender still has a grant.

`grant` refuses to create a grant without `--consent`. A grant without the
`send` scope cannot send. A message on `meshtastic` needs a grant that allows
`meshtastic`. Add the `handoff` scope when the owner wants tier handoff:

```console
offgrid mailbox grant alice bob --channels lan,meshtastic --scopes send,receive,handoff --consent
offgrid mailbox hand-up MESSAGE_ID
offgrid mailbox hand-down MESSAGE_ID
```

Revoke a grant by its id, or revoke all active grants between one sender and
an optional recipient:

```console
offgrid mailbox grants
offgrid mailbox grant-revoke grant-1 --reason "project finished"
offgrid mailbox grant-revoke alice --to bob
offgrid mailbox grants --all
```

## Offline delivery example

When the LAN or Meshtastic spool is offline, `send` returns a queued result and
writes an audit entry. When the link returns, `flush` sends queued mail in
order. The receiver calls `receive` on the same channel. Duplicate deliveries
are ignored by message id. If the owner revokes the grant before receipt, the
receiver refuses the queued message and records the refusal. Revoking a grant
blocks queued mail only when no other active grant still allows sending it on
that channel; revoking a `handoff` grant does not stop mail with its own active
`send` grant.

```console
offgrid mailbox send alice bob --subject "Visit" --body "Meet at the hall." --channel meshtastic --meshtastic-path ./shared-mesh.jsonl
offgrid mailbox flush --channel meshtastic --meshtastic-path ./shared-mesh.jsonl
offgrid mailbox receive --channel meshtastic --meshtastic-path ./shared-mesh.jsonl
```

## Audit and verification

The audit log records node setup, agents, grants, grant revocations, sends,
queueing, flushes, deliveries, refusals, blocked messages, tier handoffs and
receive refusals. Each entry stores its sequence number, UTC time, action,
actor, subject, message id, detail, previous hash and its own SHA-256 hash.
State and audit writes are serialized by a mailbox lock and roll back together
if a storage or audit write fails. New audit entries are refused if the
current chain is damaged. `audit-verify` returns a plain intact or broken
result and the first bad entry.

## State and privacy

| Path | Contents |
|---|---|
| `.offgrid/mailbox/mailbox.json` | Node, agents, grants, message records, outbox and inbox |
| `.offgrid/mailbox/audit.jsonl` | Hash-chained local audit log |
| `.offgrid/mailbox/transports/lan.jsonl` | Default LAN store-and-forward spool |
| `.offgrid/mailbox/transports/meshtastic.jsonl` | Default Meshtastic store-and-forward spool |

Files use private permissions where the operating system supports them.
Message bodies are not uploaded anywhere. Spool files and message bodies are
plain text on this machine, and any local writer that can edit a spool can
claim another agent's name; owner grants are local policy, not cryptographic
proof of identity. OffGrid does not verify agent identity, does not encrypt
message bodies at rest beyond file permissions, and does not provide an
anonymity service.

## Limits

- No cloud, account, API key, telemetry, upload, price, checkout or deletion.
- No real Meshtastic radio or LAN bridge is included or tested. The default
  spools are file-backed simulation transports. A real bridge must implement
  the same `send` and `receive` transport methods and can pass a shared spool
  path or transport object.
- A grant is owner policy on this node, not cryptographic proof of who runs
  an agent. Do not put secrets in message bodies on a shared machine or
  shared spool.
- Revocation is not a recall. Messages already delivered stay in the inbox.
- Tier handoff is local metadata only. It changes the recorded tier and
  channel and keeps a handoff trail, but it does not route the message to
  another tier node, start hardware, process the message or promise that
  another tier will answer.
- The audit log is hash-chained so edits are detectable with
  `audit-verify`. An owner who controls the machine can still delete the whole
  file, rewrite the chain or truncate the tail; only an external anchor can
  detect truncation.
- The mailbox is not an emergency service and sends no alerts by itself.
