# Operator-only container syntax checker

The optional checker parses Python syntax; it never executes the workspace file. It is not an agent tool and does not provide shell, Git, package installation or network access. If Docker is unavailable, the image is not already present, or the isolation checks fail, there is no host fallback.

Use a trusted, locally preloaded image with `/usr/local/bin/python`. Supply an immutable digest from an operator-approved source and the explicit local Unix Docker socket (prefer a dedicated rootless daemon). The socket is used by the operator process and is not mounted in the container. An invocation stages exactly one UTF-8 workspace file in a read-only bind; it requests a non-root user, network isolation, a read-only root, no added privileges or capabilities, and bounded resources. The fixture probes for loopback-only networking, its expected UID and a denied root write.

```bash
uv run --locked python -m xenteck.sandbox --workspace /path/to/test/workspace \
  --image 'python@sha256:YOUR_APPROVED_DIGEST' example.py
```

This is not a security claim for arbitrary execution or a substitute for a container/VM and daemon review. Cancellation/cleanup, hostile workloads and backup/deployment still require separate release verification.
