#!/bin/sh
#
# The pull request pipeline's checks, run on this machine. While there is no CI on your own runner,
# this is the gate before a pull request ([local_ci] required in devtools/factory/factory.toml).
#
#     sh devtools/checks/ci-local.sh           # as much as the change needs
#     sh devtools/checks/ci-local.sh --full    # everything, whatever changed
#     sh devtools/checks/ci-local.sh --base origin/uat   # a promotion PR (qa into uat): compare with its destination
#
# Stack-free: the build and test commands are `[commands]` in factory.toml (build, test, integration),
# and an empty command is reported N/A, never OK. A pack's own checks run where the pack installed
# them (each guarded by `[ -f ]`). How much runs follows what the branch changed against the base
# (`base_ref`, or the `--base` a promotion PR names, since dev is ahead of the branch it promotes - Book D176):
# `book impact --ci` names the tier - checks, build, modules or full.
#
# Stops at the first failure. On a pass over a clean tree it records PASS for the commit, with its tier,
# inside .git, where `book pr open` looks for it, and prints a "Local CI" section to paste into the
# pull request. A pass over uncommitted work, or one during which HEAD moved, records nothing and exits 3.
set -eu

full=""
given_base=""
usage="Usage: sh devtools/checks/ci-local.sh [--full] [--base origin/<the PR's destination branch>]"
while [ "$#" -gt 0 ]; do
    case "$1" in
        --full) full=yes ;;
        --base) [ "$#" -ge 2 ] || { echo "$usage"; exit 2; }; given_base="$2"; shift ;;
        *) echo "$usage"; exit 2 ;;
    esac
    shift
done

root="$(git rev-parse --show-toplevel)"
cd "$root"
work="$(git rev-parse --git-path ci-local)"
marker="$(git rev-parse --git-path factory-local-ci)"
counts="$marker.summary"
summary="$work/summary.txt"
# One run at a time per checkout: a second one cannot move the first's folder (a bare "Permission denied" on Windows).
# Say which run holds it (Book D210). The pid file is removed when this run ends, however it ends.
lock="$work.pid"
if [ -f "$lock" ]; then
    other="$(cat "$lock" 2>/dev/null || true)"
    if [ -n "$other" ] && kill -0 "$other" 2>/dev/null; then
        echo "Another ci-local.sh run (process $other) is using $work."
        echo "Wait for it, or stop it (kill $other) and run this again. Nothing was changed."
        exit 2
    fi
fi
echo "$$" > "$lock"
trap 'rm -f "$lock"' EXIT
trap 'exit 130' INT TERM
rm -rf "$work.previous"
if [ -d "$work" ]; then mv "$work" "$work.previous"; fi
mkdir -p "$work"
: > "$summary"

started=$(date +%s)
commit="$(git rev-parse HEAD)"
short="${commit%"${commit#????????????}"}"
dirty_at_start="$(git status --porcelain)"
fail() {
    echo ""
    echo "LOCAL CI FAILED at: $1"
    echo "Nothing is recorded. Fix it and run again."
    rm -f "$marker" "$counts"
    exit 1
}
step() {
    echo ""
    echo "=== $1"
}

# The same Python discovery as .githooks/pre-commit.
py=""
for candidate in python3 python "py -3"; do
    if $candidate -c pass >/dev/null 2>&1; then py="$candidate"; break; fi
done
[ -n "$py" ] || fail "no working Python (python3, python or py -3)"
setting() { # setting <table.key>: one value from factory.toml, empty when absent (exit 3); any other failure stops
    value="$($py devtools/book.py config "$1" 2>"$work/setting-error.txt")" && { printf '%s' "$value"; return 0; }
    code=$?
    [ "$code" -eq 3 ] && return 0
    cat "$work/setting-error.txt" >&2
    echo "setting $1: book config failed (exit $code)" >&2
    return 1
}
if [ -n "$given_base" ]; then
    base="$given_base"
else
    base="$(setting base_ref)" || fail "book config base_ref - the settings could not be read"
    [ -n "$base" ] || base="origin/main"
fi
case "$base" in
    origin/?*) ;;
    *) fail "the base '$base' does not name a branch on origin (origin/<branch>): the fetch and every compare need one" ;;
esac
branch="${base#origin/}"

step "Prerequisites"
echo "$($py --version 2>&1)"

step "Fetch $base, the base every branch check compares with"
fetched=""
for attempt in 1 2 3; do
    if git fetch --quiet origin "+refs/heads/$branch:refs/remotes/$base"; then fetched=yes; break; fi
    echo "fetch attempt $attempt failed; retrying in 10 s"
    sleep 10
done
[ -n "$fetched" ] || fail "git fetch origin $branch - could not check against $base"

step "Tier - how much this change needs"
carried=""
delta=""
previous="$(cat "$marker" 2>/dev/null || true)"
set -f
set -- $previous
set +f
previous_state="${1:-}"; previous_commit="${2:-}"; previous_tier="${4:-full}"; previous_base="${5:-}"
# A tier is carried only from a run against the same base: a promotion's tier is not the base branch's (Book D176).
if [ -z "$full" ] && [ "$previous_base" = "$base" ] && [ "$previous_state" = PASS ] && [ -n "$previous_commit" ] && [ "$previous_commit" != "$commit" ] \
   && [ -s "$counts" ] && git merge-base --is-ancestor "$previous_commit" "$commit" 2>/dev/null; then
    delta="$(git -c core.quotePath=false diff --name-only "$previous_commit" "$commit")" || fail "git diff $previous_commit"
    # Each changed path one argument, spaces and all.
    set --
    while IFS= read -r path; do if [ -n "$path" ]; then set -- "$@" "$path"; fi; done <<EOF
$delta
EOF
    if [ "$#" -gt 0 ] && $py devtools/book.py impact --ci "$@" | grep -qx 'tier=checks'; then
        carried="$previous_commit"
        tier="$previous_tier"
        reason="carried from ${carried%"${carried#????????????}"}: only checks-tier files changed since"
    fi
fi
if [ -z "$carried" ]; then
    set --
    if [ -n "$given_base" ]; then
        # `book impact` reads base_ref; a named base hands it what differs from that base instead.
        # From the merge base to the working tree, and untracked files: committed, uncommitted and new, as
        # `book impact` reads a branch.
        fork="$(git merge-base "$base" HEAD)" || fail "no merge base between HEAD and $base"
        promoted="$(git -c core.quotePath=false diff --name-only "$fork")" || fail "git diff $fork"
        promoted="$promoted
$(git -c core.quotePath=false ls-files --others --exclude-standard)" || fail "git ls-files --others"
        while IFS= read -r path; do if [ -n "$path" ]; then set -- "$@" "$path"; fi; done <<EOF
$promoted
EOF
        [ "$#" -gt 0 ] || fail "nothing differs from $base - a pull request into it would be empty"
    fi
    tiering="$($py devtools/book.py impact --ci "$@")" || fail "book impact --ci"
    tier="$(printf '%s\n' "$tiering" | sed -n 's/^tier=//p')"
    filter="$(printf '%s\n' "$tiering" | sed -n 's/^filter=//p')"
    reason="$(printf '%s\n' "$tiering" | sed -n 's/^reason=//p')"
    if [ -n "$full" ]; then
        tier=full; reason="--full"
        filter="$(setting commands.integration_filter)" || fail "book config commands.integration_filter"
    fi
fi
case "$tier" in
    checks|build|modules|full) ;;
    *) fail "book impact --ci named no tier (got '$tier')" ;;
esac
echo "Tier: $tier ($reason)"
echo "Tier: $tier ($reason)" >> "$summary"
if [ -n "$carried" ]; then
    # This run writes its own Tier, Repository checks, Project steps, Self-tests <folder> and AI files lines: only
    # the build and test counts are carried.
    grep -vE '^(Tier|Repository checks|Project steps[^:]*|Self-tests[^:]*|AI files):' "$counts" \
        | sed -e 's/ (carried from [0-9a-f]*)$//' -e "s/\$/ (carried from ${carried%"${carried#????????????}"})/" >> "$summary"
fi
runs() { # runs <step's lowest tier>: whether this run reaches that step
    [ -z "$carried" ] || return 1
    case "$1:$tier" in
        build:build|build:modules|build:full|integration:modules|integration:full) return 0 ;;
        *) return 1 ;;
    esac
}

step "The book, skills, private data, protected paths, commit messages, task roll-up, plans, rules, requirements"
$py devtools/checks/check-book.py || fail "check-book.py"
$py devtools/checks/check-skills.py || fail "check-skills.py"
$py devtools/checks/check-private-data.py --tracked || fail "check-private-data.py --tracked"
$py devtools/checks/check-protected-paths.py --base "$base" || fail "check-protected-paths.py"
$py devtools/checks/check-commit-msg.py --commits "$base..HEAD" || fail "check-commit-msg.py --commits"
$py devtools/checks/check-private-data.py --commits "$base..HEAD" --accepted-from "$base" || fail "check-private-data.py --commits"
$py devtools/checks/gen-task-rollup.py --check --base "$base" || fail "gen-task-rollup.py --check"
# A branch that changes code is tied to a plan: it changes one, names one, or carries a Jira key one lists (Book D180).
$py devtools/book.py plan-check --base "$base" || fail "book plan-check"
$py devtools/checks/check-rules.py --check || fail "check-rules.py --check"
# The requirements register against the source: each VERIFIED row's tests exist, and every id a test tag, a plan or
# a defect names is a row. A Book with no register yet has nothing to check, and says so.
$py devtools/checks/check-requirements.py || fail "check-requirements.py"
# Every tracked file against [[code_rules]]: the allow-lists counted both ways, the required patterns present.
$py devtools/checks/check-code-rules.py || fail "check-code-rules.py"
# The packs' checks, where installed.
if [ -f devtools/checks/check-appsettings-secrets.sh ]; then
    sh devtools/checks/check-appsettings-secrets.sh --tracked || fail "check-appsettings-secrets.sh --tracked"
fi
if [ -f devtools/checks/gen-api-contracts.py ]; then
    $py devtools/checks/gen-api-contracts.py --check || fail "gen-api-contracts.py --check"
fi
if [ -f devtools/checks/gen-database-erd.py ]; then
    $py devtools/checks/gen-database-erd.py --check || fail "gen-database-erd.py --check"
fi
if [ -f devtools/checks/check-fe-guides.py ]; then
    $py devtools/checks/check-fe-guides.py --base "$base" || fail "check-fe-guides.py"
fi
if [ -f devtools/checks/check-test-setup.py ]; then
    $py devtools/checks/check-test-setup.py || fail "check-test-setup.py"
elif $py devtools/book.py config --json book.declined 2>/dev/null | grep -q '"devtools/checks/check-test-setup.py"'; then
    # Named in `[book] declined` (the merged settings), not merely mentioned in factory.toml.
    echo "check-test-setup.py: declined in this project ([book] declined): skipped."
fi
if [ -f devtools/checks/check-dotnet.py ]; then
    $py devtools/checks/check-dotnet.py || fail "check-dotnet.py"
fi
if [ -f devtools/checks/check-workflow.py ]; then
    $py devtools/checks/check-workflow.py || fail "check-workflow.py"
fi
if [ -f devtools/checks/check-pipeline.py ]; then
    $py devtools/checks/check-pipeline.py || fail "check-pipeline.py"
fi
if [ -f devtools/checks/check-compose.py ]; then
    $py devtools/checks/check-compose.py || fail "check-compose.py"
fi
echo "Repository checks: passed" >> "$summary"
# The project's own checks ([hooks] ci_extra), after the Book's: a failure stops the run (Book D97).
project_steps="$(sh devtools/checks/project-steps.sh ci_extra)" \
    || { printf '%s\n' "$project_steps"; fail "the project's own steps ([hooks] ci_extra)"; }
printf '%s\n' "$project_steps"
printf '%s\n' "$project_steps" | tail -n 1 >> "$summary"
# Which files that steer the AI the branch changed: `book pr open` refuses a description without
# this line when there are any, so an owner's approval is asked for before the merge.
ai_line="$($py devtools/book.py ai-files --list --base "$base")" || fail "book ai-files --list ($ai_line)"
echo "$ai_line" >> "$summary"

# The Book's own self-tests: devtools/checks/run-self-tests.py over each [commands] self_tests folder,
# side by side. run-self-tests.py checks the count against discovery and fails on "Ran 0 tests" or a skip.
# They test the Book's own tooling, so a branch that leaves devtools/ and .githooks/ alone has nothing for them to
# find: they run when the branch changes either, or on --full, and the summary says when they did not.
tooling_changed=""
if [ -n "$full" ] || [ -z "$carried" ]; then
    fork="$(git merge-base "$base" HEAD 2>/dev/null)" || fork=""
    if [ -n "$full" ] || [ -z "$fork" ]; then
        tooling_changed=yes   # no merge base to compare with: run them rather than guess
    elif { git -c core.quotePath=false diff --name-only "$fork"; git -c core.quotePath=false ls-files --others --exclude-standard; } \
            | grep -qE '^(devtools|\.githooks)/'; then
        tooling_changed=yes
    fi
fi
if [ -z "$carried" ] && [ -z "$tooling_changed" ]; then
    echo "Self-tests: not run - the branch changes nothing under devtools/ or .githooks/ (--full runs them)" >> "$summary"
fi
if { [ -z "$carried" ] && [ -n "$tooling_changed" ]; } || printf '%s\n' "$delta" | grep -qE '^(devtools|\.githooks)/'; then
    step "Self-tests"
    folders="$($py devtools/book.py config --json commands.self_tests \
        | $py -c 'import json, sys; print("\n".join(json.load(sys.stdin)))' | tr -d '\r')" \
        || fail "book config --json commands.self_tests - the folders whose self-tests run"
    [ -n "$folders" ] || fail "[commands] self_tests names no folder: the self-tests would not run"
    # Every folder runs, a failure in one included: stopping at the first hides whether the others pass (Book D185).
    failed_folders=""
    for folder in $folders; do
        name="$(printf '%s' "$folder" | tr '/' '-')"
        if $py devtools/checks/run-self-tests.py "$folder" > "$work/self-tests-$name.txt" 2>&1; then
            tail -n 3 "$work/self-tests-$name.txt"
            echo "Self-tests $folder: $(grep -E '^Ran [0-9]+' "$work/self-tests-$name.txt" | tail -n 1)" >> "$summary"
        else
            cat "$work/self-tests-$name.txt"
            failed_folders="$failed_folders $folder"
        fi
    done
    [ -z "$failed_folders" ] || fail "self-tests in${failed_folders} (every folder ran)"
fi

# The stack's commands. Empty = N/A (the stack has none), said so in the summary, never "passed".
command_step() { # command_step <tier> <label> <table.key> [filter]
    command="$(setting "$3")" || fail "book config $3 - the settings could not be read"
    if ! runs "$1"; then return 0; fi
    step "$2"
    if [ -z "$command" ]; then
        echo "N/A - [$3] is empty in factory.toml"
        echo "$2: N/A (no command)" >> "$summary"
        return 0
    fi
    if [ -n "${4:-}" ]; then
        FILTER="$4" sh -c "$command" || fail "$2 ($command)"
    else
        sh -c "$command" || fail "$2 ($command)"
    fi
    echo "$2: passed ($command)" >> "$summary"
}
command_step build "Build" commands.build
command_step build "Tests" commands.test
command_step integration "Integration tests" commands.integration "${filter:-}"

minutes=$(( ($(date +%s) - started + 59) / 60 ))
when="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo ""
if [ "$(git rev-parse HEAD)" != "$commit" ]; then
    rm -f "$marker"
    echo "Checks passed, but HEAD moved during the run - NOTHING RECORDED. Run again on the commit you mean."
    exit 3
fi
if [ -n "$dirty_at_start" ] || [ -n "$(git status --porcelain)" ]; then
    rm -f "$marker"
    echo "Checks passed over uncommitted changes - NOTHING RECORDED. Commit, then run again for the PR."
    exit 3
fi
echo "PASS $commit $when $tier $base" > "$marker"
cp "$summary" "$counts"
echo "LOCAL CI PASSED for $short in ${minutes} min, tier $tier. Paste this into the pull request:"
echo ""
echo "## Local CI"
echo ""
echo "PASS on \`$short\` ($when, ${minutes} min, tier $tier - $reason, \`sh devtools/checks/ci-local.sh${given_base:+ --base $given_base}\`)"
echo ""
sed 's/^/- /' "$summary"
