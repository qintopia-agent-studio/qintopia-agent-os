"""Check only members of the detached Linux joint-test receiver group."""
import os
from pathlib import Path
import sys


def only_exited(group):
    found = False
    for entry in Path("/proc").iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            if os.getpgid(int(entry.name)) != group:
                continue
            # Recheck group after opening stat in case the pid was reused.
            # The parenthesized command can itself contain spaces or ')'.
            fields = (entry / "stat").read_bytes().rsplit(b") ", 1)[1].split()
            if int(fields[2]) != group:
                continue
            if fields[0] != b"Z":
                return False
            found = True
        except (ProcessLookupError, FileNotFoundError):
            continue
        except PermissionError:
            return False
    return found


if __name__ == "__main__":
    print("exited" if only_exited(int(sys.argv[1])) else "unconfirmed")
