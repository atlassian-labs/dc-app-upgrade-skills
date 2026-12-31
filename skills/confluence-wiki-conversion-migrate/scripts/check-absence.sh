#!/usr/bin/env bash
# Absence check for confluence-wiki-conversion-migrate. Run after a clean build:
#   bash check-absence.sh [module-dir]
# Disassembles target/classes and target/test-classes, and searches descriptors, Spring XML and the
# Spring Scanner index. Confluence 11 removes four ConfluenceWysiwygConverter methods and stops
# exporting the converter as a service, so any remaining reference to the interface, its
# implementation or the confluenceWysiwygConverter bean is reported. Only "ABSENCE CHECK PASSED"
# with exit 0 is clean. Set JAVAP when javap on PATH is not a JDK tool.
set -u
cd "${1:-.}" || { echo "ABSENCE CHECK FAILED: cannot enter ${1:-.}" >&2; exit 1; }
JAVAP=${JAVAP:-javap}
fail() { echo "ABSENCE CHECK FAILED: $*" >&2; exit 1; }

# Matched only as JVM names, so message strings that merely mention the types do not count.
REMOVED='com/atlassian/confluence/pages/wysiwyg/(Default)?ConfluenceWysiwygConverter([^A-Za-z0-9_$]|$)'

[ -n "$(find target/classes -name '*.class' -print -quit 2>/dev/null)" ] \
  || fail "no .class files under $(pwd)/target/classes; run a clean build of this module first"
set -- target/classes
if [ -d target/test-classes ]; then set -- "$@" target/test-classes
elif [ -d src/test ]; then fail "src/test exists but target/test-classes does not; build without -Dmaven.test.skip"; fi

dump=$(mktemp "${TMPDIR:-/tmp}/wiki-conversion-absence.XXXXXX") || fail "mktemp failed"
trap 'rm -f "$dump"' EXIT
classes=$(find "$@" -name '*.class' | wc -l | tr -d ' ')
find "$@" -name '*.class' -exec "$JAVAP" -v -p {} + >"$dump" \
  || fail "javap failed; put a JDK javap on PATH or set JAVAP"
parsed=$(grep -c '^Classfile ' "$dump")
[ "$parsed" -eq "$classes" ] || fail "javap disassembled $parsed of $classes class files"

removed=$(RE="$REMOVED" awk '
  /^Classfile / { cls = substr($0, 11) }
  $0 ~ ENVIRON["RE"] && !seen[cls]++ { sub(/^[ \t]+/, ""); print "bytecode: " cls " :: " $0 }' "$dump")

# Descriptors and Spring XML (*.xml) and the Spring Scanner index (META-INF/plugin-components/).
for d in src/main/resources src/test/resources; do [ -d "$d" ] && set -- "$@" "$d"; done
RESOURCE='com[.]atlassian[.]confluence[.]pages[.]wysiwyg[.](Default)?ConfluenceWysiwygConverter|["'"'"']confluenceWysiwygConverter["'"'"']'
r=$(grep -rIn --include='*.xml' -E "$RESOURCE" "$@"); [ $? -le 1 ] || fail "resource search failed"
for index in $(find "$@" -type d -path '*/META-INF/plugin-components' -print); do
  i=$(grep -rIn -E "$RESOURCE" "$index"); [ $? -le 1 ] || fail "Spring Scanner index search failed"
  r=$(printf '%s\n%s' "$r" "$i")
done

removed=$(printf '%s\n%s' "$removed" "$r" | sed '/^$/d')
if [ -z "$removed" ]; then
  echo "ABSENCE CHECK PASSED: $classes class files and resources clean in: $*"
  exit 0
fi
printf 'REMOVED API STILL REFERENCED (migration incomplete):\n%s\n' "$removed"
exit 1
