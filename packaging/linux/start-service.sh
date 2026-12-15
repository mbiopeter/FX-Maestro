#!/bin/sh
set -eu

if [ "$(uname -s)" != Linux ] || [ "$(id -u)" -eq 0 ]; then
    printf '%s\n' 'Run the boot launcher on Linux as the MT5 user.' >&2
    exit 1
fi
if [ -e .env ] || [ -L .env ]; then
    if [ ! -f .env ] || [ "$(stat -Lc '%u' .env)" != "$(id -u)" ] ||
        [ "$((0$(stat -Lc '%a' .env) & 077))" -ne 0 ]; then
        printf '%s\n' 'The project .env must be a private regular file owned by the service user (chmod 600 .env).' >&2
        exit 1
    fi
fi
for dependency in xvfb-run Xvfb xauth; do
    if ! command -v "$dependency" >/dev/null 2>&1; then
        printf 'Missing %s. Install the xvfb and xauth packages.\n' "$dependency" >&2
        exit 1
    fi
done

: "${RUNTIME_DIRECTORY:?A private runtime directory is required}"
FX_MAESTRO_STOP_FILE_UNIX=$RUNTIME_DIRECTORY/stop
export FX_MAESTRO_STOP_FILE_UNIX
rm -f -- "$FX_MAESTRO_STOP_FILE_UNIX"
xvfb_log=$RUNTIME_DIRECTORY/xvfb.log
: > "$xvfb_log"
trap '[ ! -s "$xvfb_log" ] || cat "$xvfb_log" >&2' EXIT
child=
stop() {
    trap '' TERM INT
    touch -- "$FX_MAESTRO_STOP_FILE_UNIX"
    if [ -n "$child" ]; then
        wait "$child" || :
    fi
    exit 0
}
trap stop TERM INT

boot_mode=${FX_MAESTRO_BOOT_MODE:-AUTO}
case "$boot_mode" in
    AUTO|DEMO|LIVE) ;;
    *) printf '%s\n' 'FX_MAESTRO_BOOT_MODE must be AUTO, DEMO or LIVE.' >&2; exit 2 ;;
esac

case "${1:-}" in
    '')
        case "${FX_MAESTRO_BOOT_DASHBOARD:-0}" in
            0) set -- --run --interval 240 ;;
            1) set -- --terminal ;;
            *) printf '%s\n' 'FX_MAESTRO_BOOT_DASHBOARD must be 0 or 1.' >&2; exit 2 ;;
        esac
        ;;
    --healthcheck) ;;
    *) exit 2 ;;
esac
if [ "$boot_mode" != AUTO ]; then
    set -- "$@" --mode "$boot_mode"
fi
xvfb-run -a -e "$xvfb_log" -s '-screen 0 1280x720x24 -nolisten tcp' \
    /bin/sh ./run.sh "$@" &
child=$!
wait "$child"
