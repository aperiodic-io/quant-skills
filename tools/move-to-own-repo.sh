#!/usr/bin/env bash
# Move oss/quant-skills out of dream-faster/commercials into its own repository,
# keeping its git history.
#
# Usage, from the root of a commercials checkout on main (after the PR merged):
#
#   bash oss/quant-skills/tools/move-to-own-repo.sh git@github.com:aperiodic-io/quant-skills.git
#
# Before running it, create the empty target repository on GitHub (no README, no licence,
# no .gitignore, so the first push is not rejected). Keep it private until launch day.
#
# What it does:
#   1. `git subtree split` writes a branch whose root is this folder and whose commits are
#      only the ones that touched it (the rest of commercials does not come along).
#   2. Pushes that branch to the new repository as `main`.
#   3. Leaves commercials untouched. Delete the folder there in a follow-up PR once the new
#      repository is the source of truth (the script prints the command).
set -euo pipefail

target="${1:?usage: move-to-own-repo.sh <git-url-of-the-new-empty-repo>}"
prefix="oss/quant-skills"
branch="quant-skills-export"

root="$(git rev-parse --show-toplevel)"
cd "$root"

if [ ! -d "$prefix" ]; then
  echo "error: $prefix not found; run this from a commercials checkout" >&2
  exit 1
fi
if [ -n "$(git status --porcelain -- "$prefix")" ]; then
  echo "error: uncommitted changes under $prefix; commit or stash them first" >&2
  exit 1
fi

git branch -D "$branch" >/dev/null 2>&1 || true
git subtree split --prefix="$prefix" -b "$branch"
git push "$target" "$branch:main"
git branch -D "$branch"

cat <<EOF

Done: $target now has the folder's history on main.

Next, in the new repository:
  - Settings > General: description ("Quant research skills for coding agents, each tested
    against a known answer. Backed by aperiodic.io."), website https://aperiodic.io, and topics:
    agent-skills claude-code claude-skills codex quantitative-finance quant algorithmic-trading
    backtesting market-microstructure statistical-arbitrage perpetual-futures funding-rate crypto
  - Settings > Social preview: the 1280x640 image made before launch.
  - Turn on Actions so the known-answer tests run on every PR.

Then, in commercials, a follow-up PR that removes the copy here:
  git rm -r $prefix && git commit -m "oss: quant-skills moved to its own repository"
EOF
