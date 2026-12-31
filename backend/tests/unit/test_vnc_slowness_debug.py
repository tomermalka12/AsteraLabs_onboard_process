import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "app" / "scripts" / "vnc_slowness_debug_script.sh"


@pytest.mark.parametrize("host,valid", [
    ("10.20.30.40", True), ("vnc-01.example.com", True),
    ("10.20.30", False), ("999.1.1.1", False), ("-oProxyCommand=x", False), ("host;reboot", False),
])
def test_connects_only_to_a_valid_address_without_exposing_the_password(tmp_path, host, valid):
    ssh = tmp_path / "ssh"
    ssh.write_text(f'#!/bin/sh\necho "$@" > {tmp_path}/args\ncat > {tmp_path}/stdin\n"$SSH_ASKPASS"\n')
    ssh.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
           "VNC_HOST": host, "VNC_USER": "jdoe", "VNC_PASSWORD": "p@ss 'word", "APPLY_FIXES": "n"}

    result = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=20)

    assert (result.returncode == 0) is valid
    assert (tmp_path / "args").exists() is valid
    if valid:
        args, sent = (tmp_path / "args").read_text(), (tmp_path / "stdin").read_text()
        assert f"-- {host} exec /bin/bash -s" in args
        assert "p@ss" not in args + sent
        assert "p@ss 'word" in result.stdout.splitlines()
        assert subprocess.run(["bash", "-n"], input=sent, text=True).returncode == 0
