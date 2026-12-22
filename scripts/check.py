"""Starts a copy of the stack in test mode and checks it from outside, then in a real browser."""

import subprocess
import sys

from copy_of_stack import Copy


def main() -> int:
    copy = Copy("split174-check", 8081)
    copy.remove()
    try:
        copy.compose("config", "--quiet")
        copy.compose("up", "--build", "--detach", "--wait")
        for command, folder in (
            ([sys.executable, "scripts/check_stack.py"], "."),
            ([sys.executable, "scripts/smoke.py"], "."),
            (["npx", "playwright", "test"], "frontend"),
        ):
            print("\n" + " ".join(command[-2:]), flush=True)
            if code := subprocess.run(command, cwd=folder, env=copy.env).returncode:
                print(copy.compose("logs", "api", "--tail", "40", check=False))
                return code
        return 0
    finally:
        copy.remove()


if __name__ == "__main__":
    sys.exit(main())
