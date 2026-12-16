"""Exercise key-pinned SSH against an ephemeral loopback-only status fixture."""
import argparse
import asyncio
import errno
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

HOST = "127.0.0.1"
USER = "xenteck-fixture"
REQUEST = "xenteck-fixture-status"
RESPONSE = b'{"status":"ready","scope":"synthetic-loopback"}\n'
SSH = Path("/usr/bin/ssh")
_CASES = ("status", "wrong_host", "wrong_client", "wrong_command", "shell", "forward")


def pinned_options(known):
    """The strict OpenSSH client options: only the pinned ed25519 host key in `known`, only the
    named identity, no agent, no other way to log in, no proxy, forwarding or shared connection.
    The solid room's channel (room_channel.py) uses exactly these, plus its own additions."""
    return {
        "BatchMode": "yes", "StrictHostKeyChecking": "yes", "IdentitiesOnly": "yes",
        "IdentityAgent": "none", "UserKnownHostsFile": f'"{known}"',
        "GlobalKnownHostsFile": "/dev/null", "UpdateHostKeys": "no", "CheckHostIP": "yes",
        "PasswordAuthentication": "no", "KbdInteractiveAuthentication": "no",
        "GSSAPIAuthentication": "no", "HostbasedAuthentication": "no", "ProxyCommand": "none",
        "ForwardAgent": "no", "ForwardX11": "no", "ControlMaster": "no",
        "ConnectTimeout": "3", "ConnectionAttempts": "1", "HostKeyAlgorithms": "ssh-ed25519",
    }


def _ssh_args(case, port, directory):
    if case not in _CASES or type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("select only a fixed SSH fixture case")
    known = directory / ("wrong-known-host" if case == "wrong_host" else "known-host")
    identity = directory / ("wrong-client" if case == "wrong_client" else "client")
    options = pinned_options(known)
    args = [str(SSH), "-F", "/dev/null", "-T", "-p", str(port), "-i", str(identity)]
    for name, value in options.items():
        args += ["-o", f"{name}={value}"]
    if case == "forward":
        args += ["-W", f"{HOST}:{port}"]
    args += [f"{USER}@{HOST}"]
    if case not in {"forward", "shell"}:
        args += ["unsupported-fixture-action" if case == "wrong_command" else REQUEST]
    return args


async def _client(case, port, directory):
    proc = await asyncio.create_subprocess_exec(
        *_ssh_args(case, port, directory), cwd=directory, env={"LC_ALL": "C"},
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(6):
            stdout, stderr = await proc.communicate()
        if len(stdout) > 4096 or len(stderr) > 4096:
            raise ValueError("SSH fixture reply exceeded bounds")
        return proc.returncode, stdout, stderr
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.communicate()


def _private_write(path, value):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as file:
        file.write(value)


def _check(case, result):
    code, stdout, stderr = result
    if case == "status":
        return code == 0 and stdout == RESPONSE and stderr == b""
    if case in {"wrong_command", "shell"}:
        return code == 127 and stdout == b"" and stderr == b"fixture accepts only its exact status request\n"
    diagnostic = {"wrong_host": b"Host key verification failed", "wrong_client": b"Permission denied",
                  "forward": b"administratively prohibited"}[case]
    return code == 255 and not stdout and diagnostic in stderr


async def qualify():
    if not SSH.is_file():
        raise ValueError("the rehearsal needs the system OpenSSH client")
    try:
        import asyncssh
    except ImportError:
        raise ValueError("install the locked test-ssh extra for this local rehearsal") from None
    host, wrong_host, client, wrong_client = (asyncssh.generate_private_key("ssh-ed25519") for _ in range(4))
    client_key = client.export_public_key()
    connections, accepted_channels, refused_forward = set(), [], []

    class Peer(asyncssh.SSHServer):
        def connection_made(self, conn):
            self.conn = conn
            connections.add(conn)

        def connection_lost(self, exc):
            connections.discard(self.conn)

        def begin_auth(self, username):
            return True

        def public_key_auth_supported(self):
            return True

        def validate_public_key(self, username, key):
            return username == USER and key.export_public_key() == client_key

        def connection_requested(self, *args):
            refused_forward.append(True)
            raise asyncssh.ChannelOpenError(asyncssh.OPEN_ADMINISTRATIVELY_PROHIBITED,
                                            "fixture forbids forwarding")

        def server_requested(self, *args):
            return False

    async def respond(process):
        if process.command != REQUEST or process.subsystem:
            process.stderr.write("fixture accepts only its exact status request\n")
            process.exit(127)
            return
        accepted_channels.append("status")
        process.stdout.write(RESPONSE.decode("ascii"))
        process.exit(0)

    with TemporaryDirectory(prefix="xt-ssh-fixture-") as folder:
        directory = Path(folder)
        _private_write(directory / "client", client.export_private_key("openssh"))
        _private_write(directory / "wrong-client", wrong_client.export_private_key("openssh"))
        listener = await asyncssh.listen(
            HOST, 0, config=None, server_factory=Peer, server_host_keys=[host], process_factory=respond,
            allow_pty=False, password_auth=False, kbdint_auth=False, host_based_auth=False,
            agent_forwarding=False, x11_forwarding=False, login_timeout=4,
        )
        port = listener.get_port()
        try:
            address = f"[{HOST}]:{port} ".encode("ascii")
            _private_write(directory / "known-host", address + host.export_public_key())
            _private_write(directory / "wrong-known-host", address + wrong_host.export_public_key())
            for case in _CASES:
                if not _check(case, await _client(case, port, directory)):
                    raise ValueError(f"SSH fixture did not observe the exact {case} outcome")
            if accepted_channels != ["status"] or refused_forward != [True]:
                raise ValueError("SSH fixture accepted an unexpected application request")
        finally:
            listener.close()
            await listener.wait_closed()
            remaining = list(connections)
            for conn in remaining:
                conn.abort()
            async with asyncio.timeout(3):
                await asyncio.gather(*(conn.wait_closed() for conn in remaining))
        try:
            _, writer = await asyncio.wait_for(asyncio.open_connection(HOST, port), timeout=2)
        except OSError as exc:
            if exc.errno != errno.ECONNREFUSED:
                raise ValueError("could not confirm fixture listener cleanup") from None
        else:
            writer.close()
            await writer.wait_closed()
            raise ValueError("fixture listener still accepts connections")
    if directory.exists():
        raise ValueError("fixture key directory was not cleaned up")
    return {"status": "ssh_loopback_fixture", "authenticated_status": True,
            "wrong_host_refused": True, "wrong_client_refused": True,
            "other_command_refused": True, "interactive_shell_refused": True, "forward_refused": True,
            "listener_removed": True, "fixture_keys_removed": True, "live_remote_enabled": False}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck ssh-rehearsal", description=__doc__)
    parser.parse_args(argv)
    try:
        print(json.dumps(asyncio.run(qualify()), sort_keys=True))
    except (OSError, TimeoutError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
