---
name: devctl-routing
description: Route complex development requests once through the local devctl controller.
---
Pass only the necessary objective and acceptance tests on stdin via a quoted heredoc.
Never forward credentials, raw logs or conversation history. Run
`devctl route coordinator` for design and sequencing. In an Orca coordinator add
`--from` with your session handle. If the user names an agent use `--agent`.
Use `devctl jobs` for progress. Wait for the reply or worker_done. Never duplicate a
running task. Route focused code, hard, design, trivial, test, docs, search or debug
steps one at a time, except independent read-only reviews may use --read-only.
Hand off only the previous outcome and necessary file names. At each boundary call
the router again. On pause report the reset and checkpoint key and stop. Resume
only with `devctl resume KEY` in the same workspace when eligible. Do not work
around limits. Verify results, summarize evidence and leave approvals to the user.
Use RTK only for supported noisy reads, retaining access to original output.
