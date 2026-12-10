"""Update this fork from the official Path of Building PoE2 repository.

    ai\\.venv\\Scripts\\python ai\\update.py            # merge upstream dev into the current branch + smoke test
    ai\\.venv\\Scripts\\python ai\\update.py --check    # only show what is new upstream
    ai\\.venv\\Scripts\\python ai\\update.py --push     # also push the branch after a clean update

Fork-specific changes live in files the upstream data exporter never writes (src/Modules/AIPatches.lua,
AILiveSync.lua, ai/), plus a few one-line hooks in hand-written modules, so most updates merge cleanly.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
UPSTREAM_URL = "https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2.git"
UPSTREAM_BRANCH = "dev"
CACHE = REPO / "ai" / "cache"

# Hand-written files where this fork adds hooks; a conflict here is expected to be small.
FORK_TOUCHED = [
    "src/Modules/Main.lua", "src/Modules/Data.lua", "src/Modules/CalcOffence.lua",
    "src/Modules/ModParser.lua", "src/Modules/ConfigOptions.lua", "src/Modules/BuildDisplayStats.lua",
    ".gitignore",
]


def git(*args: str, check: bool = True) -> str:
    r = subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and r.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed:\n{r.stdout}{r.stderr}")
    return r.stdout.strip()


def main() -> int:
    only_check = "--check" in sys.argv
    push = "--push" in sys.argv

    if "upstream" not in git("remote").split():
        git("remote", "add", "upstream", UPSTREAM_URL)
        print(f"added remote 'upstream' -> {UPSTREAM_URL}")

    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    print(f"branch: {branch}")
    print(f"fetching upstream/{UPSTREAM_BRANCH} ...", flush=True)
    git("fetch", "upstream", UPSTREAM_BRANCH)

    incoming = git("rev-list", "--count", f"HEAD..upstream/{UPSTREAM_BRANCH}")
    print(f"{incoming} new upstream commit(s)")
    if incoming != "0":
        print(git("log", "--oneline", "--no-decorate", f"HEAD..upstream/{UPSTREAM_BRANCH}", "-n", "40"))
        print("\nfiles changed upstream (data first):")
        stat = git("diff", "--stat=120", f"HEAD...upstream/{UPSTREAM_BRANCH}", "--", "src/Data", "src/TreeData",
                   "src/Modules", "src/Classes")
        print("\n".join(stat.splitlines()[-25:]))
    if only_check or incoming == "0":
        if incoming == "0":
            print("already up to date")
        return 0

    if git("status", "--porcelain", "--untracked-files=no"):
        print("\nYou have uncommitted changes. Commit or stash them before updating.")
        return 2

    before = git("rev-parse", "HEAD")
    print(f"\nmerging upstream/{UPSTREAM_BRANCH} into {branch} ...", flush=True)
    r = subprocess.run(["git", "merge", "--no-edit", f"upstream/{UPSTREAM_BRANCH}"], cwd=REPO,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        conflicts = git("diff", "--name-only", "--diff-filter=U", check=False).splitlines()
        print("\nMERGE CONFLICTS - the merge is left in progress so they can be resolved:")
        for f in conflicts:
            hint = " (fork hook: keep both sides)" if f in FORK_TOUCHED else ""
            print(f"  {f}{hint}")
        print("\nResolve them (or ask Claude: 'resolve the update merge conflicts'), then run:\n"
              "  git add -A && git commit --no-edit && ai\\.venv\\Scripts\\python ai\\smoke_test.py\n"
              "To cancel the update instead:  git merge --abort")
        return 3

    print(git("log", "--oneline", "-1"))
    # Force the mechanics graph to rebuild from the new data
    for name in ("mechanics.db", "entities.json"):
        p = CACHE / name
        if p.exists():
            p.unlink()

    print("\nrunning smoke test ...", flush=True)
    t = subprocess.run([sys.executable, str(REPO / "ai" / "smoke_test.py")], cwd=REPO)
    if t.returncode != 0:
        print(f"\nSmoke test FAILED. The merge is committed; to undo it:  git reset --hard {before}")
        return 4

    if push:
        print(git("push"))
    print("\nUpdate complete. Restart the Path of Building window to load the new version.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
