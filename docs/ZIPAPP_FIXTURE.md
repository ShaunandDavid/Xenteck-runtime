# Build an offline Python application fixture

The Python zipapp rehearsal builds a small, fixed application from three
committed source strings. It builds two archives from the same files and
compares them byte for byte, runs one archive in a clean working directory,
and asks the same builder to reject a package without an entrypoint. It uses
the standard library, with no dependency install or network connection.

From a trusted checkout on Linux or WSL2, select an already-loaded Python
image by its immutable repository digest, not its mutable tag:

```sh
xenteck zipapp-rehearsal --image 'python@sha256:REPLACE_WITH_LOCAL_REPO_DIGEST'
```

The command checks the local Docker endpoint and inspects the new container
before starting it. The container has no network or host mounts, a read-only
root, no added privileges, and only a small non-executable temporary
filesystem for build files. The fixture verifies these restrictions before
building. The host independently hashes the returned archive bytes and
checks its complete member list and contents without extracting or running
it. The report contains the source and archive SHA-256 digests, exact smoke
output, the missing-entrypoint result, and observed container cleanup. No
archive file is written to the caller's workspace or persisted on the host.

This is a fixed qualification example, not a project build service. It accepts
no workspace path, custom entrypoint, build configuration or user code. If
Docker is unavailable, it exits without a host build fallback. Two identical
archives on this run do not establish reproducibility across different tools,
images or operating systems.
