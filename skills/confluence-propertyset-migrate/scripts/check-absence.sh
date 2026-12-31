#!/usr/bin/env bash
# Absence check for confluence-propertyset-migrate. Run after a clean build:
#   bash check-absence.sh [module-dir] [reader-package]
# Disassembles target/classes and target/test-classes, and searches descriptors, Spring XML,
# the Spring Scanner index and the built manifest. reader-package (for example
# com.example.app.propertyset.bridge) names the bridge release's legacy reader: classes in it may
# use PropertySet, and the manifest may then import its package optionally. Only
# "ABSENCE CHECK PASSED" with exit 0 is clean. Set JAVAP when javap on PATH is not a JDK tool.
set -u
cd "${1:-.}" || { echo "ABSENCE CHECK FAILED: cannot enter ${1:-.}" >&2; exit 1; }
READER=${2:-}
JAVAP=${JAVAP:-javap}
fail() { echo "ABSENCE CHECK FAILED: $*" >&2; exit 1; }
case "$READER" in
  ''|*[!A-Za-z0-9_.]*) [ -z "$READER" ] || fail "reader-package must be a Java package name" ;;
esac
READER_PATH=$(printf '%s' "$READER" | tr . /)

# Removed types and members, matched only as JVM names, so message strings that merely mention them
# do not count.
REMOVED='com/opensymphony/module/propertyset/|com/atlassian/confluence/core/(ConfluencePropertySetManager|DefaultPropertySetManager)([^A-Za-z0-9_$]|$)|com/atlassian/confluence/user/(ConfluenceUserPropertySetFactory|DebugLoggingPropertySet)([^A-Za-z0-9_$]|$)|getPropertySet:[(]Lcom/atlassian/confluence/user/ConfluenceUser;[)]|com/atlassian/user/properties/|com/atlassian/core/propertyset/'

[ -n "$(find target/classes -name '*.class' -print -quit 2>/dev/null)" ] \
  || fail "no .class files under $(pwd)/target/classes; run a clean build of this module first"
set -- target/classes
if [ -d target/test-classes ]; then set -- "$@" target/test-classes
elif [ -d src/test ]; then fail "src/test exists but target/test-classes does not; build through test-compile or later (compile alone and -Dmaven.test.skip do not compile tests)"; fi

dump=$(mktemp "${TMPDIR:-/tmp}/propertyset-absence.XXXXXX") || fail "mktemp failed"
trap 'rm -f "$dump"' EXIT
classes=$(find "$@" -name '*.class' | wc -l | tr -d ' ')
find "$@" -name '*.class' -exec "$JAVAP" -v -p {} + >"$dump" \
  || fail "javap failed; put a JDK javap on PATH or set JAVAP"
parsed=$(grep -c '^Classfile ' "$dump")
[ "$parsed" -eq "$classes" ] || fail "javap disassembled $parsed of $classes class files"

removed=$(RE="$REMOVED" READER_PATH="$READER_PATH" awk '
  /^Classfile / { cls = substr($0, 11); allowed = ENVIRON["READER_PATH"] != "" && index(cls, "/" ENVIRON["READER_PATH"] "/") > 0 }
  !allowed && $0 ~ ENVIRON["RE"] { print "bytecode: " cls " :: " $0 }' "$dump")
reader_classes=0
[ -z "$READER_PATH" ] || reader_classes=$(grep '^Classfile ' "$dump" | grep -c "/$READER_PATH/")
[ -z "$READER" ] || [ "$reader_classes" -gt 0 ] || fail "no class of reader package $READER was built"

# Descriptors and Spring XML (*.xml) and the Spring Scanner index (META-INF/plugin-components/).
for d in src/main/resources src/test/resources; do [ -d "$d" ] && set -- "$@" "$d"; done
RESOURCE='com[.]opensymphony[.]module[.]propertyset|ConfluencePropertySetManager|DefaultPropertySetManager|ConfluenceUserPropertySetFactory|com[.]atlassian[.]user[.]properties|["'"'"'](propertySetManager|propertySetFactory)["'"'"']'
r=$(grep -rIn --include='*.xml' -E "$RESOURCE" "$@"); [ $? -le 1 ] || fail "resource search failed"
for index in $(find "$@" -type d -path '*/META-INF/plugin-components' -print); do
  i=$(grep -rIn -E "$RESOURCE" "$index"); [ $? -le 1 ] || fail "Spring Scanner index search failed"
  r=$(printf '%s\n%s' "$r" "$i")
done
[ -z "$READER_PATH" ] || r=$(printf '%s\n' "$r" | grep -v "/$READER_PATH/")

# The built manifest: unfold continuation lines, then read Import-Package.
manifest=target/classes/META-INF/MANIFEST.MF
m=""
if [ -f "$manifest" ]; then
  imports=$(awk 'sub(/\r$/, "") || 1 { if (/^ /) { line = line substr($0, 2) } else { if (line != "") print line; line = $0 } } END { print line }' "$manifest" \
    | sed -n 's/^Import-Package: //p')
  entries=$(printf '%s' "$imports" | awk 'BEGIN { RS = "," } { gsub(/^[ \n]+|[ \n]+$/, ""); if ($0 ~ /^(com\.opensymphony\.module\.propertyset|com\.atlassian\.user\.properties)/) print }')
  while IFS= read -r entry; do
    [ -n "$entry" ] || continue
    case "$entry" in
      com.opensymphony.module.propertyset*resolution:=optional*)
        [ -n "$READER" ] || m="${m}manifest: $entry (no reader package was given)"$'\n' ;;
      *) m="${m}manifest: $entry"$'\n' ;;
    esac
  done <<<"$entries"
fi

removed=$(printf '%s\n%s\n%s' "$removed" "$r" "$m" | sed '/^$/d')
if [ -z "$removed" ]; then
  echo "ABSENCE CHECK PASSED: $classes class files, resources and manifest clean in: $*${READER:+ (reader package $READER: $reader_classes classes)}"
  exit 0
fi
printf 'REMOVED API STILL REFERENCED (migration incomplete):\n%s\n' "$removed"
exit 1
