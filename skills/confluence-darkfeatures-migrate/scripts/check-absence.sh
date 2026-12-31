#!/usr/bin/env bash
# Absence check for confluence-darkfeatures-migrate. Run after a clean build:
#   bash check-absence.sh [module-dir]
# Disassembles target/classes and target/test-classes and searches descriptors,
# Spring XML and the Spring Scanner index. Only "ABSENCE CHECK PASSED" with exit 0
# is clean. Set JAVAP when javap on PATH is not a JDK tool.
set -u
cd "${1:-.}" || { echo "ABSENCE CHECK FAILED: cannot enter ${1:-.}" >&2; exit 1; }
JAVAP=${JAVAP:-javap}
fail() { echo "ABSENCE CHECK FAILED: $*" >&2; exit 1; }

# Removed APIs must be gone; unsupported APIs have no replacement and block the migration.
# Types match only fully qualified, so message strings that merely name a class do not count.
CFM='com[/.]atlassian[/.]confluence[/.]setup[/.]settings[/.]CoreFeaturesManager([^A-Za-z0-9_]|$)'
OWNER='com/atlassian/confluence/setup/settings/[A-Za-z0-9_$]+[.]'
REMOVED=$CFM'|'$OWNER'isDarkFeatureEnabled:[(]L(com/atlassian/confluence/user/ConfluenceUser|com/atlassian/user/User);Ljava/lang/String;[)]|'$OWNER'getDarkFeatures:[(]Lcom/atlassian/confluence/user/ConfluenceUser;[)]'
UNSUPPORTED=$OWNER'(enable|disable)UserFeature:[(]|[/.](DefaultDarkFeaturesManager|VacantDarkFeaturesManager|BuildNumberActivatedDarkFeatures)([^A-Za-z0-9_]|$)'

[ -n "$(find target/classes -name '*.class' -print -quit 2>/dev/null)" ] \
  || fail "no .class files under $(pwd)/target/classes; run a clean build of this module first"
set -- target/classes
if [ -d target/test-classes ]; then set -- "$@" target/test-classes
elif [ -d src/test ]; then fail "src/test exists but target/test-classes does not; build without -Dmaven.test.skip"; fi

dump=$(mktemp "${TMPDIR:-/tmp}/darkfeatures-absence.XXXXXX") || fail "mktemp failed"
trap 'rm -f "$dump"' EXIT
classes=$(find "$@" -name '*.class' | wc -l | tr -d ' ')
find "$@" -name '*.class' -exec "$JAVAP" -v -p {} + >"$dump" \
  || fail "javap failed; put a JDK javap on PATH or set JAVAP"
parsed=$(grep -c '^Classfile ' "$dump")
[ "$parsed" -eq "$classes" ] || fail "javap disassembled $parsed of $classes class files"

scan() {
  RE=$1 awk -v tag="$2" '/^Classfile / { cls = substr($0, 11) }
    $0 ~ ENVIRON["RE"] { print tag ": " cls " :: " $0 }' "$dump"
}
removed=$(scan "$REMOVED" bytecode)
unsupported=$(scan "$UNSUPPORTED" bytecode)

for d in src/main/resources src/test/resources; do [ -d "$d" ] && set -- "$@" "$d"; done
r=$(grep -rIn --exclude='*.class' -E "$CFM"'|["'"'"']coreFeaturesManager["'"'"']' "$@"); [ $? -le 1 ] || fail "resource search failed"
u=$(grep -rIn --exclude='*.class' -E 'DefaultDarkFeaturesManager|VacantDarkFeaturesManager|BuildNumberActivatedDarkFeatures' "$@"); [ $? -le 1 ] || fail "resource search failed"
removed=$(printf '%s\n%s' "$removed" "$r" | sed '/^$/d')
unsupported=$(printf '%s\n%s' "$unsupported" "$u" | sed '/^$/d')

if [ -z "$removed" ] && [ -z "$unsupported" ]; then
  echo "ABSENCE CHECK PASSED: $classes class files and resources clean in: $*"
  exit 0
fi
[ -z "$removed" ] || printf 'REMOVED API STILL REFERENCED (migration incomplete):\n%s\n' "$removed"
[ -z "$unsupported" ] || printf 'UNSUPPORTED API IN USE (migration blocked; report each):\n%s\n' "$unsupported"
exit 1
