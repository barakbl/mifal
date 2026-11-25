# Multi-node mifal (issue #58)

Several mifal instances (nodes) can serve the same GitHub repo.

- **Node name**: global setting `node_name` (default: the machine's host name), e.g. `barakbl-laptop`.
- **Claim**: a node that takes a task tags the issue `mifal:node:<name>`. Only the node holding that label runs it;
  other nodes skip the issue.
- **Atomic claiming**: a label add is not compare-and-swap, so the arbiter is a marker comment
  `<!-- mifal:claim node=<name> -->`. After posting, the node re-reads the issue's comments; the live claim comment
  with the lowest id (GitHub numbers comments serially) wins. A loser edits its own comment to `claim-released` and
  backs off; the winner adds the label. Two nodes checking at the same moment can never both take a task.
- **Auto-take**: every sync pass (`poll_interval_s`) a node with free capacity takes Ready tasks nobody holds, oldest
  first, skipping blocked ones. Capacity = the repo's `max_concurrent` minus this node's queued/running runs (the
  limit is per node; the repo setting `max_concurrent`, default 1).
- **Allow list**: only tasks whose creator is in `auto_take_authors` (GitHub login or public email; default
  `barak.bloch@gmail.com`) are auto-taken. Others are never auto-taken; moving one to Ready by hand on a node claims
  it for that node. A task another node holds is refused (HTTP 409 `claimed_by_node`).
- **Stale claims**: there is no automatic expiry. If a node dies, return the task to Backlog (board or API): that
  removes every `mifal:node:*` label and releases the claim comments, so any node can take it again. Closing the
  issue releases it too.
