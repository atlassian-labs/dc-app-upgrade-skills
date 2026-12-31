#!/usr/bin/env bash
set -Eeuo pipefail
IFS=$'\n\t'

skill_name=commons-lang-migrate
legacy_namespace=com.atlassian.gzipfilter.org.apache.commons.lang
recipe_name=com.atlassian.dc.p9enablement.migrate.MigrateRepackagedCommonsLang
module_path=${1:?Usage: apply-openrewrite.sh <product-module-path>}
workspace=$(pwd -P)

log() { printf '[%s] %s\n' "$skill_name" "$*"; }
fail() { printf '[%s] error: %s\n' "$skill_name" "$*" >&2; exit 1; }

# An absolute path inside the repository root is accepted in its relative form.
if [[ "$module_path" == /* && -d "$module_path" ]]; then
    absolute_module=$(cd "$module_path" && pwd -P)
    if [[ "$absolute_module" == "$workspace"/* ]]; then
        module_path=${absolute_module#"$workspace"/}
    fi
fi
[[ "$module_path" == "./" ]] && module_path=.
[[ "$module_path" != /* && "$module_path" != *..* ]] || \
    fail "Module path must be relative to the repository root ($workspace): $module_path"
if [[ -n "${PRODUCT_MODULE_PATH:-}" && "$module_path" != "$PRODUCT_MODULE_PATH" ]]; then
    fail "Requested module does not match PRODUCT_MODULE_PATH: $module_path"
fi

module_directory=$(cd "$workspace/$module_path" 2>/dev/null && pwd -P) || \
    fail "Selected module does not exist: $module_path"
[[ "$module_directory" == "$workspace" || "$module_directory" == "$workspace"/* ]] || \
    fail "Selected module escapes the repository root: $module_path"
[[ -f "$module_directory/pom.xml" ]] || fail "Selected module is missing pom.xml: $module_path"

# Build through the parent reactor when its pom.xml lists the module (the module
# may sit at the repository root's level or deeper); otherwise the module builds
# on its own, as a standalone plugin does.
maven_project=(-f "$module_directory/pom.xml")
reactor_module=
if [[ "$module_directory" != "$workspace" ]]; then
    reactor_directory=$(cd "$module_directory/.." && pwd -P)
    reactor_module=${module_directory##*/}
    if [[ -f "$reactor_directory/pom.xml" ]] &&
        grep -Eq "<module>[[:space:]]*(\./)?$reactor_module/?[[:space:]]*</module>" "$reactor_directory/pom.xml"; then
        maven_project=(-f "$reactor_directory/pom.xml" -pl "./$reactor_module")
    else
        reactor_module=
    fi
fi

script_directory=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
recipe_project=$(cd "$script_directory/../../../recipes/openrewrite" && pwd -P)
[[ -f "$recipe_project/pom.xml" ]] || fail "Installed OpenRewrite recipe project is missing"

maven_bin=${MAVEN_BIN:-}
if [[ -z "$maven_bin" ]]; then
    maven_bin=$(command -v mvn || true)
fi
[[ -n "$maven_bin" && -x "$maven_bin" ]] || fail "Maven is unavailable"

run_maven() {
    "$maven_bin" --batch-mode --no-transfer-progress "$@"
}

recipe_build_marker="$recipe_project/target/.recipe-catalog-installed"
if [[ ! -f "$recipe_build_marker" ]]; then
    log "Building installed OpenRewrite recipe catalog"
    run_maven -f "$recipe_project/pom.xml" \
        -DskipRecipeTests -Dmaven.test.skip=true clean install
    mkdir -p "$(dirname "$recipe_build_marker")"
    touch "$recipe_build_marker"
else
    log "Reusing installed OpenRewrite recipe catalog"
fi

if [[ -n "$reactor_module" ]]; then
    log "Installing selected reactor dependencies"
    run_maven "${maven_project[@]}" -U -am -DskipTests install
fi

log "Applying $recipe_name to $module_path"
# rewrite:run compiles the module's tests again. Packaging in the install step
# can extract bundled dependencies, including their module-info.class, into
# target/classes; test compilation would then switch to the module path and
# lose the classpath test dependencies, so start from a clean module.
run_maven "${maven_project[@]}" -U \
    clean org.openrewrite.maven:rewrite-maven-plugin:6.44.0:run \
    -Drewrite.recipeArtifactCoordinates=com.atlassian.dc.p9enablement:migration-recipes:1.0.0-SNAPSHOT \
    -Drewrite.activeRecipes="$recipe_name"

log "APPLIED: migrated $legacy_namespace with $recipe_name"
