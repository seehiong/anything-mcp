---
type: Playbook
title: Check an OKF bundle over MCP
description: Confirm that the MCP server loads the intended knowledge directory.
tags: [okf, mcp, smoke test]
sources:
  - id: acp-status-call
    title: Recorded knowledge_status call through the anything-acp proxy
    resource: acp://recordings/proxy_cd5263e66b/20261220_171511_proxy_cd5263e66b.jsonl/1
---

# Check an OKF bundle over MCP

1. Start the MCP server with the intended knowledge directory.
2. Call `knowledge_status` from an MCP client.
3. Compare `concept_count` with the number of concepts you expect and investigate
   any entries in `issues`.

In the recorded smoke test, `knowledge_status` returned two readable concepts
with an empty issues list.[^acp-status-call] That count describes the bundle
at the time of the call, before this playbook was added.

[^acp-status-call]: The original tool call and response preview are available
    through `anything-mcp evidence show` after importing the cited recording.
