# Fix: the SQLite writer must survive an abandoned reply

The SQLite writer thread answers almost every request with an `expect()`. When
nobody is waiting for the reply anymore, the thread panics.

The Raft apply waits for its reply without a timeout, so this takes a cancelled
apply. Two ways to get there:

- The application drops its Tokio runtime without `Client::shutdown()` while a
  write is running.
- The application cancels `start_node()`, for example with a timeout, while the
  node replays its log. This one was found by reading the code, not reproduced.

The panic skips the metadata persist and leaves the lock file behind, so the
next start treats the node as crashed: a rebuild with `auto-heal`, a panic
without it.

This logs an abandoned reply, including the error it carried, and goes on. The
result of the request stands either way. The writer of the external state
machine already ignores abandoned replies.

## Earlier review

#359 first made the writer ignore these replies too. That part was taken out in
review, because the panic is deliberate. Here every abandoned reply is logged.

## Not covered

- A process that exits right after dropping the runtime can still end before
  the writer has finished, and then leaves the lock file as before.
- Without `Client::shutdown()`, the writer stops only when every `Client` is gone.
- If a snapshot install is cancelled, the database holds the new snapshot but
  its file is not published. The next start handles this. A hard kill during
  that start can still leave a node that needs a manual restore. The old panic
  forced a rebuild instead.

## Tested

On `d0b92c4`, macOS arm64, Rust 1.97.1, without S3:

- A single node whose runtime is dropped during a write: before, the writer
  panics and the lock file stays. After, it shuts down cleanly.
- Five new tests cover every request kind that could panic. All five fail
  without the fix.
- The unit tests, every integration test and the doc tests pass. The integration
  tests ran before the last edits, which changed only comments, tests and the
  changelog.
- Clippy reports nothing in the changed file. Rust 1.97.1 reports
  `doc_markdown` and `Duration` lints elsewhere, the same with and without this
  change.

Not run: S3 tests, minimal versions, MSRV, the FIPS build, the examples, Linux
and Windows. So `just verify` has not been run as a whole.

## AI assistance

Prepared with Anthropic Claude Opus 5.6 through Claude Code, and reviewed by a
second Claude agent. Human review is pending.
