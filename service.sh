#!/bin/sh
set -eu

if [ "$(uname -s)" != Linux ]; then
    printf '%s\n' 'The FX-Maestro system service requires Linux and systemd.' >&2
    exit 1
fi

cd "$(dirname "$0")"
project=$(pwd -P)
unit=fx-maestro.service
destination=/etc/systemd/system/$unit

render_unit() {
    # Use the invoking account under sudo, or the current account for validation.
    service_user=${SUDO_USER:-$(id -un)}
    if [ "$(id -u "$service_user")" -eq 0 ]; then
        printf '%s\n' 'Run from your non-root MT5 account using sudo for installation.' >&2
        exit 1
    fi
    # systemd expands percent specifiers in WorkingDirectory.
    escaped_project=$(printf '%s' "$project" | sed 's/[%]/%%/g')
    # Reject control characters, which can split or change a unit directive.
    if [ "$(printf '%s' "$escaped_project" | LC_ALL=C tr -d '[:cntrl:]')" != "$escaped_project" ]; then
        printf '%s\n' 'The repository path must not contain control characters.' >&2
        exit 1
    fi
    while IFS= read -r line; do
        printf '%s\n' "$line"
        if [ "$line" = '[Service]' ]; then
            printf 'User=%s\nWorkingDirectory=%s\n' "$service_user" "$escaped_project"
        fi
    done < packaging/linux/"$unit"
}

require_root() {
    if [ "$(id -u)" -ne 0 ]; then
        printf 'Run sudo sh service.sh %s from your MT5 account.\n' "$1" >&2
        exit 1
    fi
}

case "${1:-}" in
    install)
        require_root install
        staging=$(mktemp -d)
        trap 'rm -rf -- "$staging"' EXIT
        render_unit > "$staging/$unit"
        systemd-analyze verify "$staging/$unit"
        install -m 0644 "$staging/$unit" "$destination"
        systemctl daemon-reload
        ;;
    uninstall)
        require_root uninstall
        if [ -f "$destination" ]; then
            systemctl disable --now "$unit"
            rm -f -- "$destination"
            systemctl daemon-reload
        fi
        ;;
    render) render_unit ;;
    start|stop|restart|enable|disable|status)
        action=$1
        shift
        exec systemctl "$action" "$unit" "$@"
        ;;
    logs)
        shift
        exec journalctl --namespace=fx-maestro -u "$unit" "$@"
        ;;
    *)
        printf '%s\n' 'Usage: sh service.sh {install|uninstall|start|stop|restart|enable|disable|status|logs|render}' >&2
        exit 2
        ;;
esac
