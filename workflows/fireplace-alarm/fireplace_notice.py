"""Install this fixed no-agent script in Anan's Profile scripts/ (no arguments)."""
import re
import socket
import struct
import sys
from pathlib import Path

ROOT = Path('/var/lib/qintopia-anan-alarm-tickets')
ENDPOINT = '\0qintopia.fireplace.anan.v1'


def main():
    cwd = Path.cwd()
    if cwd.parent != ROOT or not re.fullmatch('[a-f0-9]{32}', cwd.name):
        return
    # Linux abstract socket, scoped to the host namespace; trust only the ticket
    # directory owner. No channel credentials or write access to the alarm DB.
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(5)
        sock.connect(ENDPOINT)
        _, uid, _ = struct.unpack('3i', sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid != ROOT.stat().st_uid:
            return
        sock.sendall(cwd.name.encode('ascii'))
        sock.shutdown(socket.SHUT_WR)
        with sock.makefile('rb') as stream:
            data = stream.read(8193)
        if 0 < len(data) <= 8192:
            sys.stdout.buffer.write(data)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        # Hermes delivers stdout; never turn a failure into a group message.
        pass
