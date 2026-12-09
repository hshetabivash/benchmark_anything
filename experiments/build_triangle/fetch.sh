#!/bin/sh
# Fetch the pinned sources for the build-triangle experiment into ./sources.
#
#   SQLite 3.55.0  (github.com/sqlite/sqlite, tag version-3.55.0)
#   simdjson 5.4.1 (github.com/simdjson/simdjson, tag v5.4.1)
#
# SQLite's single-file amalgamation (sqlite3.c) is generated once here with
# the project's own configure script, outside any timing; it needs no Tcl.
set -e
cd "$(dirname "$0")"
mkdir -p sources
cd sources

fetch() {  # name url tag commit
    if [ ! -d "$1" ]; then
        git -c advice.detachedHead=false clone -q --depth 1 --branch "$3" "$2" "$1"
    fi
    actual=$(git -C "$1" rev-parse HEAD)
    if [ "$actual" != "$4" ]; then
        echo "$1: expected commit $4, got $actual" >&2
        exit 1
    fi
}

fetch sqlite https://github.com/sqlite/sqlite version-3.55.0 65ceee7c97b1ec3db2c2e76a78f3c254abc1d473
fetch simdjson https://github.com/simdjson/simdjson v5.4.1 e1aec421bdbb6c0c177ba2c7c8ebb353faa11f5b

if [ ! -f sqlite-amalgamation/sqlite3.c ]; then
    mkdir -p sqlite-amalgamation
    (cd sqlite-amalgamation && ../sqlite/configure --disable-tcl > configure.log 2>&1 && make sqlite3.c > make.log 2>&1)
fi
cp sqlite/test/speedtest1.c sqlite-amalgamation/
echo "sources ready in $(pwd)"
