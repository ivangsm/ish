#!/bin/sh
# Runs inside an Alpine container with the workspace mounted at /src (read-only)
# and the matching Blood Linux release tarball at /tmp/blood.tar.gz.
set -eu
: "${BLOOD_VERSION:?set BLOOD_VERSION}"
: "${MUSL_TARGET:?set MUSL_TARGET to an *-unknown-linux-musl triple}"

apk add --no-cache clang gcc musl-dev make git zsh python3 file gcompat libc6-compat curl ca-certificates >/dev/null
mkdir -p /opt/blood
tar -xzf /tmp/blood.tar.gz -C /opt/blood
# Blood invokes clang with -B/usr/lib and -L/usr/lib for musl targets. Alpine keeps
# the GCC runtime in /usr/lib/gcc/<triple>/<version>, so expose it where clang looks.
for f in /usr/lib/gcc/*/*/*.o /usr/lib/gcc/*/*/*.a; do ln -sf "$f" /usr/lib/; done

cp -a /src /work
cd /work
rm -f ish
rm -rf .blood
export PATH=/opt/blood:$PATH
export BLOOD_NATIVE_TARGET="$MUSL_TARGET"

test "$(blood --version | awk '{print $2}')" = "$BLOOD_VERSION"
VERSION=$(awk -F'"' '/version:/ {print $2; exit}' package.blood)
make test
make integration
file ish
file ish | grep -q "statically linked"
test "$(./ish version | awk '{print $2}')" = "$VERSION"
musl_target="$(uname -s)-$(uname -m)-musl"
archive="dist/ish-${VERSION}-${musl_target}.tar.gz"
make package TARGET="$musl_target"
test -f "$archive"
(cd dist && sha256sum -c "$(basename "$archive").sha256")
if [ -n "${PACKAGE_OUT:-}" ]; then
    mkdir -p "$PACKAGE_OUT"
    cp "$archive" "$archive.sha256" "$PACKAGE_OUT/"
fi
