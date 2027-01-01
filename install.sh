#!/bin/sh
# Install or update ish from a GitHub release without compiling.
set -eu

fail() {
    printf 'ish install: %s\n' "$*" >&2
    exit 1
}

have() {
    command -v "$1" >/dev/null 2>&1
}

if [ -n "${ISH_INSTALL_DIR:-}" ]; then
    install_dir=$ISH_INSTALL_DIR
else
    [ -n "${HOME:-}" ] || fail "HOME is not set; set ISH_INSTALL_DIR"
    install_dir="$HOME/.local/bin"
fi
version=${ISH_VERSION:-}
api=${ISH_RELEASES_API:-https://api.github.com/repos/ivangsm/ish/releases/latest}
base=${ISH_DOWNLOAD_BASE:-https://github.com/ivangsm/ish/releases/download}

if have curl; then
    fetch() { curl -fsSL --max-time 30 "$1"; }
    download() { curl -fsSL --max-time 30 -o "$2" "$1"; }
elif have wget; then
    fetch() { wget -q -T 30 -O - "$1"; }
    download() { wget -q -T 30 -O "$2" "$1"; }
else
    fail "curl or wget is required"
fi

have tar || fail "tar is required"
if have sha256sum; then
    sha_file() { sha256sum "$1" | awk '{print $1}'; }
elif have shasum; then
    sha_file() { shasum -a 256 "$1" | awk '{print $1}'; }
else
    fail "sha256sum or shasum is required"
fi

uname_s=$(uname -s)
uname_m=$(uname -m)
case "$uname_s" in
    Darwin)
        case "$uname_m" in
            arm64|aarch64) target=Darwin-arm64 ;;
            *) fail "unsupported macOS architecture: $uname_m" ;;
        esac
        ;;
    Linux)
        case "$uname_m" in
            x86_64|amd64) arch=x86_64 ;;
            aarch64|arm64) arch=aarch64 ;;
            *) fail "unsupported Linux architecture: $uname_m" ;;
        esac
        musl=
        for ld in /lib/ld-musl-*.so.* /lib/ld-musl-*.so /usr/lib/ld-musl-*.so.* /usr/lib/ld-musl-*.so; do
            if [ -e "$ld" ]; then
                musl=1
            fi
        done
        if [ -n "$musl" ]; then
            target="Linux-${arch}-musl"
        else
            target="Linux-${arch}"
        fi
        ;;
    *)
        fail "unsupported operating system: $uname_s"
        ;;
esac

if [ -n "$version" ]; then
    version=${version#v}
else
    json=$(fetch "$api") || fail "cannot fetch latest release from $api"
    version=$(printf '%s\n' "$json" | sed -n 's/.*"tag_name"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -n 1)
    [ -n "$version" ] || fail "cannot parse latest version from $api"
    version=${version#v}
fi

case "$version" in
    ''|*[!0-9.]*|.*|*.) fail "invalid version: $version" ;;
esac
old_ifs=$IFS
IFS=.
set -- $version
IFS=$old_ifs
[ "$#" -eq 3 ] || fail "invalid version: $version"
for part in "$@"; do
    case "$part" in
        ''|*[!0-9]*) fail "invalid version: $version" ;;
    esac
done

asset="ish-${version}-${target}.tar.gz"
url="$base/v${version}/$asset"
sha_url="$url.sha256"

[ ! -d "$install_dir/ish" ] || fail "install destination is a directory: $install_dir/ish"
mkdir -p "$install_dir" || fail "cannot create $install_dir"
tmp=$(mktemp -d "$install_dir/.ish-install.XXXXXX") || fail "cannot create temporary directory in $install_dir"
cleanup() {
    rm -rf "$tmp"
}
trap cleanup 0
trap 'cleanup; exit 1' 1 2 15

download "$url" "$tmp/$asset" || fail "cannot download $url"
checksum=$(fetch "$sha_url") || fail "cannot download $sha_url"
expected=$(printf '%s\n' "$checksum" | awk 'NR == 1 {print $1}' | tr 'A-F' 'a-f')
[ "${#expected}" -eq 64 ] || fail "invalid checksum file from $sha_url"
case "$expected" in
    *[!0-9a-f]*) fail "invalid checksum file from $sha_url" ;;
esac
actual=$(sha_file "$tmp/$asset")
[ "$actual" = "$expected" ] || fail "checksum mismatch for $asset"

mkdir -p "$tmp/unpack"
tar -xzf "$tmp/$asset" -C "$tmp/unpack" ish || fail "cannot extract $asset"
[ -f "$tmp/unpack/ish" ] && [ ! -L "$tmp/unpack/ish" ] || fail "archive ish is not a regular file"
[ -x "$tmp/unpack/ish" ] || fail "downloaded binary is not executable"
candidate_out="$tmp/candidate.out"
"$tmp/unpack/ish" version >"$candidate_out" 2>/dev/null &
candidate_pid=$!
candidate_ticks=0
while kill -0 "$candidate_pid" 2>/dev/null; do
    if [ "$candidate_ticks" -ge 10 ]; then
        kill -9 "$candidate_pid" 2>/dev/null || :
        wait "$candidate_pid" 2>/dev/null || :
        fail "downloaded binary version check timed out"
    fi
    sleep 1
    candidate_ticks=$((candidate_ticks + 1))
done
if ! wait "$candidate_pid"; then
    fail "downloaded binary is not executable"
fi
got=$(cat "$candidate_out")
[ "$got" = "ish $version" ] || fail "downloaded binary version mismatch: $got"
chmod 755 "$tmp/unpack/ish"
mv -f "$tmp/unpack/ish" "$install_dir/ish" || fail "cannot install ish into $install_dir"
[ -f "$install_dir/ish" ] && [ -x "$install_dir/ish" ] || fail "installed file is not executable: $install_dir/ish"

printf 'installed ish %s to %s\n' "$version" "$install_dir/ish"
case ":${PATH:-}:" in
    *":$install_dir:"*) ;;
    *) printf 'Add %s to PATH to run ish from new shells.\n' "$install_dir" >&2 ;;
esac
