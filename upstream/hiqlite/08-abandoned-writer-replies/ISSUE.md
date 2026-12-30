# SQLite writer panics when the runtime is dropped during a write: how should this be handled?

In #359 you asked whether anyone had actually produced a panic at the writer's
reply `expect()`s, and if so, how and when. I can produce one on `d0b92c4`, and
would like to ask which fix you want before opening a PR.

## How it happens

The application drops its Tokio runtime while a write is still running, without
calling `Client::shutdown()` first:

1. The Raft apply sends the write to the writer thread and awaits the reply.
2. The runtime goes away. The apply is cancelled and its receiver is dropped.
3. The writer is a plain thread, so it finishes the statement, then panics with
   `oneshot tx to never be dropped`.

The panic skips `finish_shutdown()`, so the metadata is not persisted and the
lock file stays. If the process lives on and every `Client` is gone, for example
in tests or when an application restarts its node in-process, the writer had time
to close cleanly but did not. The next start sees the lock file: it rebuilds the
state machine with `auto-heal`, and panics without it.

I know the docs say to always shut a node down gracefully, and this case does
not. I have not seen data loss or inconsistency from it.

From reading the code, cancelling `start_node()` during log replay, for example
with a timeout, should end the same way. I have not reproduced that one.

## Reproduction

A single node with default features. The insert has to still be running after
400 ms and finish within the following 12 s. Save as
`hiqlite/tests/dropped_runtime.rs` and run
`cargo test -p hiqlite --test dropped_runtime`:

```rust
use hiqlite::{Node, NodeConfig};
use std::time::Duration;

#[test]
fn runtime_dropped_during_write() {
    let dir = "../target/test_data/dropped_runtime";
    let _ = std::fs::remove_dir_all(dir);
    std::fs::create_dir_all(dir).unwrap();

    let config = NodeConfig {
        node_id: 1,
        nodes: vec![Node {
            id: 1,
            addr_raft: "127.0.0.1:36902".into(),
            addr_api: "127.0.0.1:36901".into(),
        }],
        data_dir: dir.into(),
        secret_raft: "SuperSecureSecret1337".into(),
        secret_api: "SuperSecureSecret1337".into(),
        ..Default::default()
    };

    let rt = tokio::runtime::Builder::new_multi_thread()
        .enable_all()
        .build()
        .unwrap();
    rt.block_on(async {
        let client = hiqlite::start_node(config).await.unwrap();
        client.wait_until_healthy_db().await;
        client
            .execute("CREATE TABLE t (id INTEGER PRIMARY KEY)", vec![])
            .await
            .unwrap();
        tokio::spawn(async move {
            let _ = client
                .execute(
                    "INSERT INTO t WITH RECURSIVE c(x) AS \
                     (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x < 6000000) \
                     SELECT x FROM c",
                    vec![],
                )
                .await;
        });
        tokio::time::sleep(Duration::from_millis(400)).await;
    });
    rt.shutdown_background();

    // give the writer thread time to finish the insert
    std::thread::sleep(Duration::from_secs(12));
    assert!(
        !std::path::Path::new(dir)
            .join("state_machine/lock")
            .exists(),
        "the writer left its lock file behind"
    );
}
```

It fails, two runs out of two:

```text
thread '<unnamed>' panicked at hiqlite/src/store/state_machine/sqlite/writer.rs:223:40:
oneshot tx to never be dropped: Ok(6000000)

thread 'runtime_dropped_during_write' panicked at hiqlite/tests/dropped_runtime.rs:50:5:
the writer left its lock file behind
```

## Which fix would you accept?

1. **Log and go on.** The writer logs an abandoned reply, as a warning, or as an
   error if the request had failed, and closes normally once every `Client` is
   gone. I have this ready with tests, and the test above passes with it. It is
   close to what you turned down in #359, except that the reply is not dropped
   silently. Your objection still applies in part: a real
   logic error would show up as a log line, not a panic. One case also gets
   worse: if a snapshot install is cancelled, the panic forces a rebuild on the
   next start. Without it, a hard kill during that start can leave a node that
   needs a manual restore.
2. **Tell the two cases apart.** Keep the panic, except when the Raft side has
   gone away as a whole. A dropped receiver on a running node stays loud. I have
   not designed this yet.
3. **Leave the code as it is** and document that dropping the runtime without
   `Client::shutdown()` counts as a crash.

I lean towards 2 if you want to keep the panic as a check, and am fine with 3.

---

Prepared with Anthropic Claude through Claude Code. The reproduction above was
run on macOS arm64 with Rust 1.97.1; the `start_node()` case was only read in
the source.
