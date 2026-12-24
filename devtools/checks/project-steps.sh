#!/bin/sh
#
# The project's own steps for one hook: `[hooks] <key>` in factory.toml, each a script path from the repository
# root, run with `sh` in order; the first that fails stops, and so does a path that does not exist.
#
#     sh devtools/checks/project-steps.sh ci_extra
#
# ci-local.sh and the packs' CI files (bitbucket-pipelines.yml, .github/workflows/book.yml) run `ci_extra` after the Book's checks, so a project adds a check
# of its own without declining the Book's files (Book D97). The pre-commit hook runs `pre_commit_extra` itself.
# The last line it prints says how many steps ran; ci-local.sh copies it into the Local CI summary.
set -eu

key="${1:-}"
case "$key" in
    ""|*[!a-z_]*) echo "Usage: sh devtools/checks/project-steps.sh <[hooks] key, such as ci_extra>" >&2; exit 2 ;;
esac
root="$(git rev-parse --show-toplevel)"
cd "$root"

# The same Python discovery as .githooks/pre-commit.
py=""
for candidate in python3 python "py -3"; do
    if $candidate -c pass >/dev/null 2>&1; then py="$candidate"; break; fi
done
[ -n "$py" ] || { echo "project-steps: no working Python (python3, python or py -3)" >&2; exit 1; }

# Exit 3 from `book config` is a key the settings do not hold (a Book from before it): no steps.
code=0
json="$($py devtools/book.py config --json "hooks.$key")" || code=$?
if [ "$code" -eq 3 ]; then json="[]"; elif [ "$code" -ne 0 ]; then
    echo "project-steps: book config hooks.$key failed (exit $code)" >&2
    exit 1
fi
steps="$(printf '%s' "$json" | $py -c '
import json, sys
value = json.load(sys.stdin)
if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
    sys.exit("a list of script paths")
print("\n".join(value))')" || { echo "project-steps: [hooks] $key is not a list of script paths" >&2; exit 1; }
steps="$(printf '%s\n' "$steps" | tr -d '\r')"

if [ -z "$steps" ]; then
    echo "Project steps ([hooks] $key): none"
    exit 0
fi
printf '%s\n' "$steps" | {
    ran=0
    while IFS= read -r step; do
        [ -n "$step" ] || continue
        if [ ! -f "$step" ]; then
            echo "project-steps: [hooks] $key names $step, which does not exist." >&2
            exit 1
        fi
        echo "--- $step"
        # Its own empty stdin: the step list is this loop's, and a step that reads stdin would eat the rest.
        sh "$step" </dev/null || { echo "project-steps: [hooks] $key: $step failed." >&2; exit 1; }
        ran=$((ran + 1))
    done
    echo "Project steps ([hooks] $key): $ran passed"
}
