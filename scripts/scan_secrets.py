"""Fail when a key could be published: in any tracked file, or anywhere in the git history."""

import re
import subprocess
import sys

KEYS = re.compile(
    rb"AIza[0-9A-Za-z_-]{30,}|AQ\.[0-9A-Za-z_-]{30,}|gsk_[0-9A-Za-z]{30,}|sk-[0-9A-Za-z_-]{30,}"
    rb"|(?:GEMINI|GROQ)_API_KEY[ \t]*[=:][ \t]*[\"']?[0-9A-Za-z_.-]{16,}"
)


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], capture_output=True, check=True).stdout  # noqa: S603, S607


def main() -> int:
    problems = [
        name for name in git("ls-files").decode().splitlines()
        if name.rsplit("/", 1)[-1].startswith(".env") and name != ".env.example"
    ]  # fmt: skip
    for number, line in enumerate(git("log", "-p", "--all", "--no-color").splitlines()):
        if KEYS.search(line):
            problems.append(f"history line {number}")
    for name in git("ls-files", "-co", "--exclude-standard").decode().splitlines():
        with open(name, "rb") as f:
            if KEYS.search(f.read()):
                problems.append(name)
    print("possible secrets:", problems) if problems else print("no secrets found")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
