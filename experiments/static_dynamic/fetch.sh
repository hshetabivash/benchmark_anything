#!/bin/sh
# Fetch the pinned sources for the static vs dynamic experiment into ./sources
# and build musl into ./sources/musl-install. SQLite's amalgamation comes from
# experiments/build_triangle (run its fetch.sh first).
#
#   Lua 5.5.1   github.com/lua/lua    tag v5.5.1
#   musl 1.2.6  github.com/kraj/musl  tag v1.2.6 (a mirror of git.musl-libc.org)
set -e
cd "$(dirname "$0")"
mkdir -p sources
cd sources
fetch() {  # name url tag commit
    [ -d "$1" ] || git -c advice.detachedHead=false clone -q --depth 1 --branch "$3" "$2" "$1"
    actual=$(git -C "$1" rev-parse HEAD)
    [ "$actual" = "$4" ] || { echo "$1: expected commit $4, got $actual" >&2; exit 1; }
}
fetch lua https://github.com/lua/lua v5.5.1 7579fc9d7ed90240487251dfb69168f8e64e9294
fetch musl https://github.com/kraj/musl v1.2.6 9fa28ece75d8a2191de7c5bb53bed224c5947417
if [ ! -x musl-install/bin/musl-gcc ]; then
    (cd musl && ./configure --prefix="$(pwd)/../musl-install" CC=gcc > ../musl-configure.log 2>&1 \
        && make -j"$(nproc)" > ../musl-make.log 2>&1 && make install > ../musl-install.log 2>&1)
fi
[ -f ../../build_triangle/sources/sqlite-amalgamation/sqlite3.c ] || ../../build_triangle/fetch.sh
echo "sources ready"
