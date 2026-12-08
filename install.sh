#!/usr/bin/env bash
# One-step installer for the media server.
#
#   ./install.sh
#
# On the Razer (Windows 11), you don't run this yourself: install-windows.ps1
# sets up WSL and Docker Desktop and then runs it inside WSL. It also works
# directly on a Fedora computer, on a Mac with OrbStack, and in an OrbStack
# Fedora machine.
#
# Run it from the clean-homemedia folder as your normal user (it asks for your
# password with sudo when it needs to install something). It is safe to run
# again at any time: it skips what is already done, never changes the
# database password once it exists, and never deletes anything.
#
# What it does, in order:
#   1. Windows (WSL) and Mac: checks Docker Desktop / OrbStack answers.
#      Fedora: installs Docker and Docker Compose (Docker's own repository).
#   2. NVIDIA graphics card: checks containers can use it (Windows: the
#      Windows driver is used as it is). Fedora: installs the NVIDIA driver
#      (RPM Fusion) and the NVIDIA Container Toolkit; a new driver needs one
#      restart, the script says when, and you run it again afterwards.
#   3. Writes .env with a generated database password and webhook password,
#      your media folder, your home-network address, and production settings.
#   4. Makes the backups folder (owned by user 1000, like the containers).
#   5. Optionally serves the site over HTTPS on your Tailscale address
#      (docs/security.md, step 2); installs Tailscale on Fedora, and uses the
#      Windows Tailscale app from WSL.
#   6. Builds and starts everything, waits until the page answers, and prints
#      the address and the setup code for the first account.
#
# Options (all optional; without them it asks):
#   --media PATH      your videos folder
#   --cpu             don't use an NVIDIA card even if there is one
#   --tailscale       set up Tailscale remote access
#   --no-tailscale    skip Tailscale
#   --lan             let phones, tablets and TVs on the home network open it
#   --no-lan          only this computer and Tailscale can open it
#   --yes             don't ask; take the defaults (or the options above)
#   --help            show this text

set -euo pipefail

# ---------------------------------------------------------------- helpers ---

say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
info() { printf '    %s\n' "$*"; }
warn() { printf '\033[33m    ! %s\033[0m\n' "$*" >&2; }
die() { printf '\n\033[31mStopped: %s\033[0m\n' "$*" >&2; exit 1; }

ASSUME_YES=0
MEDIA_ARG=""
FORCE_CPU=0
TAILSCALE_CHOICE=""   # "", yes, no
LAN_CHOICE=""         # "", yes, no

# ask "Question" "default" -> prints the answer (the default with --yes or
# when there is no keyboard).
ask() {
    local question=$1 default=${2:-} reply
    if [ "$ASSUME_YES" = 1 ] || [ ! -t 0 ]; then
        printf '%s\n' "$default"
        return
    fi
    if [ -n "$default" ]; then
        read -r -p "    $question [$default]: " reply
    else
        read -r -p "    $question: " reply
    fi
    printf '%s\n' "${reply:-$default}"
}

# yes_no "Question" y|n -> exit status 0 for yes.
yes_no() {
    local answer
    answer=$(ask "$1 (y/n)" "$2")
    case "$answer" in [Yy]*) return 0 ;; *) return 1 ;; esac
}

# sudo only when we aren't root already.
as_root() {
    if [ "$(id -u)" = 0 ]; then "$@"; else sudo "$@"; fi
}

random_secret() {
    # 40 letters and digits: no characters that need quoting in .env.
    LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 40 || true
}

# ----------------------------------------------------------- .env editing ---

ENV_FILE=.env

# Reads the forms Docker Compose accepts in .env: KEY=value, KEY = value,
# export KEY=value, KEY='literal' and KEY="with \" escapes". The last
# assignment wins, as in Compose.
env_get() {
    [ -f "$ENV_FILE" ] || return 0
    K=$1 awk '
        BEGIN { k = ENVIRON["K"] }
        {
            line = $0
            sub(/^[ \t]*(export[ \t]+)?/, "", line)
            if (index(line, k) != 1) next
            rest = substr(line, length(k) + 1)
            if (rest !~ /^[ \t]*=/) next
            sub(/^[ \t]*=[ \t]*/, "", rest)
            if (rest ~ /^\x27/) {                      # single quotes: literal
                rest = substr(rest, 2); sub(/\x27.*$/, "", rest)
            } else if (rest ~ /^"/) {                  # double quotes: \" \\ $$
                rest = substr(rest, 2); out = ""
                for (i = 1; i <= length(rest); i++) {
                    c = substr(rest, i, 1)
                    if (c == "\\") { i++; out = out substr(rest, i, 1) }
                    else if (c == "$" && substr(rest, i + 1, 1) == "$") { out = out "$"; i++ }
                    else if (c == "\"") break
                    else out = out c
                }
                rest = out
            } else {                                   # unquoted: " #" starts a comment
                sub(/[ \t]+#.*$/, "", rest); sub(/[ \t]+$/, "", rest)
            }
            value = rest; found = 1
        }
        END { if (found) print value }
    ' "$ENV_FILE"
}

# env_quote VALUE: the value as Compose reads it back literally.
env_quote() {
    case "$1" in
        *[!A-Za-z0-9_./:,@%+=-]*) ;;
        *) printf '%s' "$1"; return ;;
    esac
    case "$1" in
        *"'"*) printf '"%s"' "$(printf '%s' "$1" | sed -e 's/[\\"]/\\&/g' -e 's/\$/$$/g')" ;;
        *) printf "'%s'" "$1" ;;
    esac
}

# env_set KEY VALUE: replace the KEY assignment(s) (in any form env_get
# reads), or add one at the end.
env_set() {
    local key=$1 tmp line
    line="$key=$(env_quote "$2")"
    touch "$ENV_FILE"
    chmod 600 "$ENV_FILE"
    tmp=$(mktemp "$ENV_FILE.XXXXXX")
    K=$key L=$line awk '
        BEGIN { k = ENVIRON["K"]; l = ENVIRON["L"] }
        {
            t = $0
            sub(/^[ \t]*(export[ \t]+)?/, "", t)
            if (index(t, k) == 1 && substr(t, length(k) + 1) ~ /^[ \t]*=/) {
                if (!done) { print l; done = 1 }
                next
            }
            print
        }
        END { if (!done) print l }
    ' "$ENV_FILE" >"$tmp"
    chmod 600 "$tmp"
    mv "$tmp" "$ENV_FILE"
}

# env_default KEY VALUE: only set it if .env doesn't have it yet.
# The COMPOSE_FILE list with the NVIDIA add-on on ($1 = 1) or off, keeping
# any other files someone added (an override file, say) in their order.
compose_files() {
    local list="docker-compose.yml" f
    [ "$1" = 1 ] && list="$list:docker-compose.nvidia.yml"
    local IFS=':'
    for f in $(env_get COMPOSE_FILE); do
        case "${f#./}" in "" | docker-compose.yml | docker-compose.nvidia.yml) ;; *) list="$list:$f" ;; esac
    done
    printf '%s' "$list"
}

env_default() {
    if [ -z "$(env_get "$1")" ]; then env_set "$1" "$2"; fi
}

# add_hostnames NAME...: add names to PUBLIC_HOSTNAMES, keeping the ones there.
add_hostnames() {
    local current name list
    current=$(env_get PUBLIC_HOSTNAMES)
    list=$current
    for name in "$@"; do
        [ -n "$name" ] || continue
        case ",$list," in *",$name,"*) continue ;; esac
        list=${list:+$list,}$name
    done
    if [ "$list" != "$current" ]; then env_set PUBLIC_HOSTNAMES "$list"; fi
}

# windows_to_wsl_path 'D:\Media' -> /mnt/d/Media (only inside WSL; other
# paths are returned as they are).
windows_to_wsl_path() {
    local p=$1 drive rest
    if [ "$PLATFORM" = wsl ] && printf '%s' "$p" | grep -Eq '^[A-Za-z]:([\\/]|$)'; then
        drive=$(printf '%s' "${p:0:1}" | tr '[:upper:]' '[:lower:]')
        rest=${p:2}
        rest=${rest//\\//}
        p="/mnt/$drive${rest}"
        p=${p%/}
    fi
    printf '%s\n' "$p"
}

# ------------------------------------------------------------- platform ---

PLATFORM=""     # wsl, fedora, orbstack-fedora, mac, other-linux
FEDORA_VERSION=""

detect_platform() {
    if [ "$(uname -s)" = Darwin ]; then
        PLATFORM=mac
        return
    fi
    # WSL 2 on Windows (any distribution), with Docker Desktop.
    if grep -qi microsoft /proc/version 2>/dev/null || [ -n "${WSL_DISTRO_NAME:-}" ]; then
        PLATFORM=wsl
        return
    fi
    if [ -r /etc/os-release ]; then
        # shellcheck disable=SC1091
        . /etc/os-release
        if [ "${ID:-}" = fedora ]; then
            FEDORA_VERSION=${VERSION_ID:-}
            if [ -d /opt/orbstack-guest ] || uname -r | grep -qi orbstack; then
                PLATFORM=orbstack-fedora
            else
                PLATFORM=fedora
            fi
            return
        fi
    fi
    PLATFORM=other-linux
}

# ------------------------------------------------------------- 1. Docker ---

DOCKER=(docker)

docker_works() {
    "${DOCKER[@]}" compose version >/dev/null 2>&1 && "${DOCKER[@]}" info >/dev/null 2>&1
}

# Docker publishes Fedora packages a little after each Fedora release. If this
# version isn't there yet, use the newest older one (the packages are the same
# static programs, so that works fine).
docker_repo_version() {
    local v=$FEDORA_VERSION arch tries=0
    arch=$(uname -m)
    while [ "$tries" -lt 4 ]; do
        if curl -fsSL -o /dev/null "https://download.docker.com/linux/fedora/$v/$arch/stable/repodata/repomd.xml"; then
            printf '%s\n' "$v"
            return
        fi
        v=$((v - 1))
        tries=$((tries + 1))
    done
    return 1
}

install_docker() {
    say "1. Docker"
    if [ "$PLATFORM" = wsl ]; then
        if ! docker_works && sudo -n true 2>/dev/null; then DOCKER=(sudo docker); fi
        docker_works || die "Docker isn't answering here. Open Docker Desktop on Windows, and in Settings → Resources → WSL integration turn it on for '${WSL_DISTRO_NAME:-this distribution}'. Then run this again."
        info "Using Docker Desktop: $("${DOCKER[@]}" compose version)"
        return
    fi
    if [ "$PLATFORM" = mac ]; then
        command -v docker >/dev/null || die "the docker command isn't installed. Install OrbStack (docs/install-mac.md, step 1) and open it, then run this again."
        docker_works || die "Docker isn't answering. Open OrbStack (its icon should be in the menu bar), then run this again."
        info "Using OrbStack's Docker."
        return
    fi
    if [ "$PLATFORM" = other-linux ]; then
        if ! docker_works && sudo -n true 2>/dev/null; then DOCKER=(sudo docker); fi
        docker_works || die "Docker isn't answering. Install Docker Engine (docs.docker.com/engine/install) and start it, then run this again."
        info "Using the Docker that's already installed."
        return
    fi
    if [ "$(id -u)" != 0 ]; then DOCKER=(sudo docker); fi

    # Fedora's own "moby-engine" Docker turns on SELinux labels, which stops
    # containers reading the code and media folders. Docker's own build doesn't.
    if rpm -q moby-engine >/dev/null 2>&1; then
        die "Fedora's own Docker (moby-engine) is installed. It blocks the containers from reading your folders (SELinux). Remove it with: sudo dnf remove moby-engine  (your images are kept) and run this again."
    fi

    if command -v docker >/dev/null && rpm -q docker-ce >/dev/null 2>&1; then
        info "Docker is already installed."
    else
        local repo_version
        repo_version=$(docker_repo_version) || die "couldn't reach download.docker.com. Check the internet connection and run this again."
        if [ "$repo_version" != "$FEDORA_VERSION" ]; then
            warn "Docker has no packages for Fedora $FEDORA_VERSION yet; using the Fedora $repo_version ones."
        fi
        info "Adding Docker's package repository and installing Docker…"
        as_root dnf -y install dnf-plugins-core curl
        as_root curl -fsSL -o /etc/yum.repos.d/docker-ce.repo https://download.docker.com/linux/fedora/docker-ce.repo
        if [ "$repo_version" != "$FEDORA_VERSION" ]; then
            as_root sed -i "s/\$releasever/$repo_version/g" /etc/yum.repos.d/docker-ce.repo
        fi
        as_root dnf -y install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    fi

    if command -v systemctl >/dev/null && [ -d /run/systemd/system ]; then
        as_root systemctl enable --now docker >/dev/null
    fi
    # So you can type "docker …" without sudo after your next login.
    if [ "$(id -u)" != 0 ] && ! id -nG "$(id -un)" | tr ' ' '\n' | grep -qx docker; then
        as_root usermod -aG docker "$(id -un)"
        info "Added you to the docker group (takes effect next time you log in; until then use sudo docker)."
    fi
    docker_works || die "Docker is installed but not answering. See: sudo systemctl status docker"
    info "Docker is ready: $("${DOCKER[@]}" compose version)"
}

# ----------------------------------------------------- 2. NVIDIA graphics ---

USE_GPU=0
GPU_CHECK_UNKNOWN=0   # 1 = the test couldn't run (its image didn't download)

has_nvidia_card() {
    if command -v lspci >/dev/null; then
        lspci -nn 2>/dev/null | grep -Ei 'vga|3d|display' | grep -qi nvidia
    else
        grep -qi '0x10de' /sys/bus/pci/devices/*/vendor 2>/dev/null
    fi
}

secure_boot_on() {
    command -v mokutil >/dev/null && mokutil --sb-state 2>/dev/null | grep -qi 'enabled'
}

install_nvidia() {
    say "2. Graphics card"
    if [ "$FORCE_CPU" = 1 ]; then
        info "Skipped (--cpu): video conversion uses the processor."
        return
    fi
    case "$PLATFORM" in
        wsl)
            if [ ! -e /usr/lib/wsl/lib/nvidia-smi ] && ! command -v nvidia-smi >/dev/null; then
                info "No NVIDIA driver visible from Windows: video conversion uses the processor."
                info "(If the Razer's card should be used, update the NVIDIA driver in Windows and run this again.)"
                return
            fi
            gpu_container_check
            return ;;
        mac | orbstack-fedora)
            info "Running on a Mac (OrbStack): containers can't use a graphics card here, so"
            info "video conversion uses the processor. That's expected; on the Razer with"
            info "Fedora installed directly, the NVIDIA card is used."
            return ;;
        other-linux)
            # No driver install here, but use a card that's already set up
            # (driver + NVIDIA Container Toolkit, docs/install-linux.md), so
            # a rerun doesn't quietly switch it back to the processor.
            if command -v nvidia-smi >/dev/null && nvidia-smi >/dev/null 2>&1 \
                && command -v nvidia-ctk >/dev/null; then
                gpu_container_check
                return
            fi
            info "Not Fedora: skipping the driver install. Video conversion uses the processor."
            info "(For an NVIDIA card, see docs/install-linux.md, then run this again.)"
            return ;;
    esac
    if ! has_nvidia_card; then
        info "No NVIDIA card found: video conversion uses the processor."
        return
    fi

    # The driver. A marker remembers that we asked for a restart, so a driver
    # that still doesn't load after it means "carry on without the card"
    # instead of asking for restarts for ever.
    local marker=.install-nvidia-restart boot_id
    boot_id=$(cat /proc/sys/kernel/random/boot_id 2>/dev/null || echo unknown)
    if command -v nvidia-smi >/dev/null && nvidia-smi >/dev/null 2>&1; then
        rm -f "$marker"
        info "NVIDIA driver is working: $(nvidia-smi --query-gpu=name,driver_version --format=csv,noheader | head -n 1)"
    elif [ -f "$marker" ] && [ "$(cat "$marker")" = "$boot_id" ]; then
        say "Restart needed"
        info "The NVIDIA driver is installed but only loads after a restart."
        info "Restart (sudo reboot), then run ./install.sh again."
        exit 0
    elif [ -f "$marker" ]; then
        warn "The NVIDIA driver still doesn't load after the restart, so video conversion"
        warn "uses the processor for now. Common causes: Secure Boot key not enrolled"
        warn "(the blue 'MOK management' screen), or a card too old for the current driver."
        warn "Check with: nvidia-smi   Then run ./install.sh again to switch to the card."
        rm -f "$marker"
        return
    else
        if ! rpm -q akmod-nvidia >/dev/null 2>&1; then
            info "Installing the NVIDIA driver from RPM Fusion…"
            as_root dnf -y install \
                "https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-$FEDORA_VERSION.noarch.rpm" \
                "https://mirrors.rpmfusion.org/nonfree/fedora/rpmfusion-nonfree-release-$FEDORA_VERSION.noarch.rpm" \
                || true   # already installed is fine
            as_root dnf -y install akmod-nvidia xorg-x11-drv-nvidia-cuda xorg-x11-drv-nvidia-cuda-libs
        fi
        if secure_boot_on; then
            warn "Secure Boot is on. The driver must be signed with a key your computer trusts."
            as_root kmodgenca -a >/dev/null 2>&1 || true
            if ! mokutil --test-key /etc/pki/akmods/certs/public_key.der 2>/dev/null | grep -qi 'already enrolled'; then
                info "Choose a one-time password now; you type it once after the restart,"
                info "on a blue screen titled 'MOK management': Enroll MOK → Continue → Yes."
                as_root mokutil --import /etc/pki/akmods/certs/public_key.der
            fi
        fi
        info "Building the driver for this kernel (can take 5 minutes)…"
        as_root akmods --force >/dev/null 2>&1 || true
        as_root dracut --force >/dev/null 2>&1 || true
        printf '%s\n' "$boot_id" >"$marker"
        say "Restart needed"
        info "The NVIDIA driver is installed. Restart the computer (sudo reboot),"
        info "then run ./install.sh again: it carries on from here."
        exit 0
    fi

    # The NVIDIA Container Toolkit lets Docker hand the card to containers.
    if ! command -v nvidia-ctk >/dev/null; then
        info "Installing the NVIDIA Container Toolkit…"
        as_root curl -fsSL -o /etc/yum.repos.d/nvidia-container-toolkit.repo \
            https://nvidia.github.io/libnvidia-container/stable/rpm/nvidia-container-toolkit.repo
        as_root dnf -y install nvidia-container-toolkit
    fi
    if ! grep -q nvidia /etc/docker/daemon.json 2>/dev/null; then
        as_root nvidia-ctk runtime configure --runtime=docker >/dev/null
        as_root systemctl restart docker
    fi

    gpu_container_check
}

gpu_container_check() {
    info "Checking that containers can see the card…"
    # The test image is downloaded first, on its own: a failed download
    # (Docker Hub refusing for a while) says nothing about the card, while a
    # test that runs and fails means the card really can't be used.
    if ! "${DOCKER[@]}" image inspect fedora:45 >/dev/null 2>&1 \
        && ! "${DOCKER[@]}" pull -q fedora:45 >/dev/null; then
        GPU_CHECK_UNKNOWN=1
        warn "Couldn't download the small test image (fedora:45), so the card couldn't be checked."
        return
    fi
    if "${DOCKER[@]}" run --rm --gpus all -e NVIDIA_DRIVER_CAPABILITIES=compute,video,utility \
        fedora:45 nvidia-smi -L; then
        USE_GPU=1
        info "Yes: video conversion will use the graphics card (NVENC)."
    else
        warn "Containers can't reach the card, so video conversion uses the processor."
        warn "Everything else works. docs/troubleshooting.md explains how to check this."
    fi
}

# --------------------------------------------------------- 3. Settings ---

COMPOSE_PROJECT=""

compose_project() {
    if [ -z "$COMPOSE_PROJECT" ]; then
        COMPOSE_PROJECT=$("${DOCKER[@]}" compose config --format json 2>/dev/null \
            | sed -n 's/^ *"name": *"\([^"]*\)".*/\1/p' | head -n 1)
        [ -n "$COMPOSE_PROJECT" ] || COMPOSE_PROJECT=$(basename "$(pwd -P)" | tr '[:upper:]' '[:lower:]')
    fi
    printf '%s\n' "$COMPOSE_PROJECT"
}

# Is there already a database volume for this folder's server?
database_exists() {
    [ -n "$("${DOCKER[@]}" volume ls -q \
        --filter "label=com.docker.compose.project=$(compose_project)" \
        --filter label=com.docker.compose.volume=pgdata 2>/dev/null)" ]
}

# start_database: starts only the database and waits until it's ready.
# Stops the install with Compose's own message if it can't start (a busy
# port, a disk problem, an old PostgreSQL 17 volume), because that isn't a
# password problem and trying other passwords wouldn't help.
DATABASE_STARTED=""
start_database() {
    [ -z "$DATABASE_STARTED" ] || return 0
    local out
    if ! out=$("${DOCKER[@]}" compose up -d --wait db 2>&1); then
        printf '%s\n' "$out" >&2
        "${DOCKER[@]}" compose logs --tail 15 db >&2 2>/dev/null || true
        die "the existing database didn't start (messages above), so its password can't be checked. docs/troubleshooting.md has the usual causes, including an old PostgreSQL 17 database. Nothing was changed."
    fi
    DATABASE_STARTED=1
}

# database_password_works PASSWORD: tries to sign in to the running database
# with PASSWORD over the network, the way the backend does (inside its own
# container PostgreSQL lets anyone in without a password, so the check runs
# from a separate one). The user and database names are read from the
# running container, so values from .env or the shell both count. The
# password goes through a private file, not the command line, where other
# programs on the computer could see it.
database_password_works() {
    start_database
    local user db pwfile ok=1
    user=$("${DOCKER[@]}" compose exec -T db printenv POSTGRES_USER 2>/dev/null | tr -d '\r')
    db=$("${DOCKER[@]}" compose exec -T db printenv POSTGRES_DB 2>/dev/null | tr -d '\r')
    user=${user:-postgres}; db=${db:-$user}
    pwfile=$(mktemp)
    chmod 600 "$pwfile"
    printf 'PGPASSWORD=%s\n' "$1" > "$pwfile"
    if "${DOCKER[@]}" run --rm --network "$(compose_project)_default" --env-file "$pwfile" \
        postgres:19-alpine psql -h db -U "$user" -d "$db" -tAc 'select 1' >/dev/null 2>&1; then
        ok=0
    fi
    rm -f "$pwfile"
    return "$ok"
}

LAN_ADDRESS=""

detect_lan_address() {
    if [ "$PLATFORM" = wsl ]; then
        # WSL has its own internal address; other devices use Windows' one.
        # shellcheck disable=SC2016  # PowerShell's $_, not the shell's
        LAN_ADDRESS=$(powershell.exe -NoProfile -Command \
            '(Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -ne $null -and $_.NetAdapter.Status -eq "Up" } | Select-Object -First 1).IPv4Address.IPAddress' \
            2>/dev/null | tr -d '\r' | head -n 1 || true)
    elif [ "$PLATFORM" = mac ]; then
        LAN_ADDRESS=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || true)
    else
        # The address used to reach the internet = the home-network address.
        LAN_ADDRESS=$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -n 1 || true)
    fi
}

write_settings() {
    say "3. Settings (.env)"
    # The password in the copy from the previous run, read before the copy is
    # replaced (it may be the only place left that has it).
    local saved_password
    saved_password=$(ENV_FILE="$ENV_FILE.before-install" env_get POSTGRES_PASSWORD)
    if [ -f "$ENV_FILE" ]; then
        info "Keeping your existing .env and only adding what's missing."
        if [ -n "$(env_get POSTGRES_PASSWORD)" ] || [ -z "$saved_password" ]; then
            cp -p "$ENV_FILE" "$ENV_FILE.before-install"
            chmod 600 "$ENV_FILE.before-install"   # has the same passwords as .env
            info "(Copy of the old one: .env.before-install)"
        fi
    fi

    # Never replace an existing database password: the database was created
    # with it, and a new one would lock the server out of its own data.
    if [ -z "$(env_get POSTGRES_PASSWORD)" ]; then
        if database_exists; then
            # The database exists but .env has no password. PostgreSQL only
            # reads the password when it first creates the database, so find
            # the one it was made with: the copy of the old .env, or
            # docker-compose.yml's built-in one. Never guess a new one.
            local candidate found=""
            for candidate in "$saved_password" changeme_local_dev; do
                [ -n "$candidate" ] || continue
                if database_password_works "$candidate"; then found=$candidate; break; fi
            done
            if [ -z "$found" ]; then
                die "your database already exists, but .env has no POSTGRES_PASSWORD and neither the old .env copy nor the built-in password opens it. Find the password it was created with (your password manager, or a copy of .env), add a line POSTGRES_PASSWORD=that-password to .env, and run this again. Nothing was changed."
            fi
            env_set POSTGRES_PASSWORD "$found"
            if [ "$found" = changeme_local_dev ]; then
                warn "Your database already exists and uses the built-in password, so it's kept."
                warn "Fine while the database only answers this computer (it does)."
            else
                info "Restored the database password from .env.before-install."
            fi
        else
            env_set POSTGRES_PASSWORD "$(random_secret)"
            info "Generated a database password."
        fi
    fi
    if [ -z "$(env_get LIBRARY_WEBHOOK_TOKEN)" ]; then
        env_set LIBRARY_WEBHOOK_TOKEN "$(random_secret)"
        info "Generated a password for the Sonarr/Radarr download webhook."
    fi

    # Media folder.
    local media default_media
    default_media=$(env_get MEDIA_HOST_PATH)
    [ -n "$default_media" ] || default_media="$HOME/Media"
    while :; do
        if [ -n "$MEDIA_ARG" ]; then media=$MEDIA_ARG; else
            media=$(ask "Where are your videos? (full path of the folder)" "$default_media")
        fi
        media=${media%/}
        case "$media" in "~"/*) media="$HOME/${media#\~/}" ;; esac
        media=$(windows_to_wsl_path "$media")
        if [ -d "$media" ]; then break; fi
        if [ "$ASSUME_YES" = 1 ] || [ ! -t 0 ] || [ -n "$MEDIA_ARG" ]; then
            die "the media folder '$media' doesn't exist. Run again with --media /path/to/your/videos"
        fi
        warn "'$media' isn't a folder on this computer. Try again."
    done
    media=$(cd "$media" && pwd -P)
    env_set MEDIA_HOST_PATH "$media"
    info "Videos: $media (read-only for the server)"
    case "$media" in
        /mnt/[a-z]/*)
            # Windows doesn't tell Linux when files change on its drives, so
            # new videos are found by the regular re-check: make it 2 minutes.
            env_default LIBRARY_RESCAN_SECONDS 120
            info "Windows drive: new videos appear within 2 minutes (or at once via the Sonarr/Radarr webhook)." ;;
    esac
    if [ "$PLATFORM" != mac ] && [ "$PLATFORM" != wsl ] && [ "$(id -u)" != 1000 ]; then
        warn "The server reads your videos as user number 1000; make sure that user can read $media."
    fi

    # Production settings for everyday use (a "development" you chose on
    # purpose, e.g. on the Mac while changing the page, is kept).
    env_default FRONTEND_MODE production
    if [ -z "$(env_get TZ)" ]; then
        local tz=""
        if command -v timedatectl >/dev/null; then tz=$(timedatectl show -p Timezone --value 2>/dev/null || true); fi
        if [ -z "$tz" ] && [ -L /etc/localtime ]; then tz=$(readlink /etc/localtime | sed 's|.*/zoneinfo/||'); fi
        [ -n "$tz" ] && env_set TZ "$tz"   # the nightly backup runs at 03:30 in this time zone
    fi

    # Graphics card: Compose reads COMPOSE_FILE from .env, so a plain
    # "docker compose up -d" later includes the NVIDIA add-on too.
    if [ "$USE_GPU" = 1 ]; then
        env_set COMPOSE_FILE "$(compose_files 1)"
    elif [ "$GPU_CHECK_UNKNOWN" = 1 ] && case "$(env_get COMPOSE_FILE)" in *nvidia*) true ;; *) false ;; esac; then
        # The card worked on an earlier run and only the test's download
        # failed, so keep using it. (A test that ran and failed switches to
        # the processor below: the backend couldn't start while asking
        # Docker for a card it can't give.)
        warn "Keeping the graphics card from the last run. Use ./install.sh --cpu to switch it off."
    else
        env_set COMPOSE_FILE "$(compose_files 0)"
    fi

    # Home network.
    detect_lan_address
    local open_lan=$LAN_CHOICE
    if [ -z "$open_lan" ]; then
        # On a rerun, keep the earlier answer as the default.
        local lan_default=y
        [ "$(env_get BIND_ADDRESS)" = 127.0.0.1 ] && lan_default=n
        if yes_no "Let phones, tablets and TVs at home open it (home Wi-Fi, plain http)?" "$lan_default"; then
            open_lan=yes; else open_lan=no; fi
    fi
    if [ "$open_lan" = yes ]; then
        env_set BIND_ADDRESS 0.0.0.0
        local name
        name=$(uname -n)
        add_hostnames "$LAN_ADDRESS" "${name%%.*}"
        # Secure-only cookies would stop sign-in over plain http at home.
        env_set COOKIE_SECURE false
    else
        env_set BIND_ADDRESS 127.0.0.1
    fi
}

# ------------------------------------------------------- 4. Backups folder ---

make_backups_folder() {
    say "4. Backups folder"
    local dir
    dir=$(env_get BACKUP_HOST_PATH)
    if [ -z "$dir" ]; then
        dir=./backups
        mkdir -p "$dir" 2>/dev/null \
            || die "can't create the backups folder $dir. Check that you can write to this folder and run this again."
    elif [ ! -d "$dir" ]; then
        # A folder you chose (often on another drive) is never created here:
        # if that drive isn't plugged in, creating it would quietly put the
        # backups on the system disk instead.
        die "the backups folder $dir (BACKUP_HOST_PATH in .env) doesn't exist. If it's on a drive, plug the drive in. Otherwise create the folder yourself (mkdir -p \"$dir\"), or remove BACKUP_HOST_PATH from .env to use ./backups, and run this again."
    fi
    # The backup container runs as user 1000 (see docker-compose.yml).
    if [ "$PLATFORM" != mac ] && [ "$(stat -c %u "$dir")" != 1000 ]; then
        as_root chown 1000:1000 "$dir" \
            || die "can't give the backup container (user 1000) its folder $dir. Change BACKUP_HOST_PATH in .env to a folder on a normal Linux drive and run this again."
    fi
    info "Nightly database backups go to $dir (the newest 14 are kept)."
}

# ------------------------------------------------------------ 5. Tailscale ---

TAILSCALE_NAME=""

setup_tailscale() {
    say "5. Remote access (Tailscale)"
    local want=$TAILSCALE_CHOICE
    if [ -z "$want" ]; then
        if yes_no "Set up Tailscale so you can watch away from home (free; needs a Tailscale account)?" n; then
            want=yes; else want=no; fi
    fi
    if [ "$want" != yes ]; then
        info "Skipped. You can run ./install.sh --tailscale later."
        return
    fi
    if [ "$PLATFORM" = mac ] || [ "$PLATFORM" = other-linux ]; then
        info "On this computer, follow docs/security.md step 2 to set up Tailscale by hand."
        return
    fi
    if [ "$PLATFORM" = wsl ]; then
        # Tailscale runs in Windows (Docker Desktop's ports are on Windows'
        # localhost); WSL can start Windows programs directly.
        local ts=""
        if command -v tailscale.exe >/dev/null; then ts=tailscale.exe
        elif [ -x "/mnt/c/Program Files/Tailscale/tailscale.exe" ]; then ts="/mnt/c/Program Files/Tailscale/tailscale.exe"
        fi
        if [ -z "$ts" ]; then
            warn "Tailscale isn't installed in Windows. install-windows.ps1 can install it, or get it"
            warn "from tailscale.com/download, sign in, and run ./install.sh --tailscale again."
            return
        fi
        TS=("$ts")
    else
        TS=(as_root tailscale)
        install_tailscale_fedora
    fi
    tailscale_serve
}

TS=()

install_tailscale_fedora() {
    if ! command -v tailscale >/dev/null; then
        info "Installing Tailscale…"
        as_root curl -fsSL -o /etc/yum.repos.d/tailscale.repo https://pkgs.tailscale.com/stable/fedora/tailscale.repo
        as_root dnf -y install tailscale
    fi
    as_root systemctl enable --now tailscaled >/dev/null
}

tailscale_serve() {
    if ! "${TS[@]}" status >/dev/null 2>&1; then
        info "Sign in to Tailscale: open the link below on any device."
        "${TS[@]}" up
    fi

    TAILSCALE_NAME=$("${TS[@]}" status --json | tr -d '\r' | sed -n 's/^ *"DNSName": *"\([^"]*\)\.*".*/\1/p' | head -n 1)
    TAILSCALE_NAME=${TAILSCALE_NAME%.}
    if [ -z "$TAILSCALE_NAME" ]; then
        warn "Couldn't read this computer's Tailscale name; finish with docs/security.md step 2."
        return
    fi
    # The page on https://NAME and the backend on https://NAME:8000
    # (the page always looks for the backend on port 8000 of its own name).
    if "${TS[@]}" serve --bg 3000 >/dev/null && "${TS[@]}" serve --bg --https=8000 8000 >/dev/null; then
        add_hostnames "$TAILSCALE_NAME"
        info "Away from home: https://$TAILSCALE_NAME (on devices signed in to your Tailscale)."
        if [ "$(env_get BIND_ADDRESS)" = 127.0.0.1 ]; then
            env_set COOKIE_SECURE true   # only reachable over https now
        fi
    else
        TAILSCALE_NAME=""
        warn "Tailscale couldn't serve HTTPS. In https://login.tailscale.com/admin/dns turn on"
        warn "MagicDNS and 'Enable HTTPS', then run ./install.sh --tailscale again."
    fi
}

# ------------------------------------------------------------- 6. Start ---

wait_for() {
    # wait_for URL SECONDS
    local url=$1 limit=$2 waited=0
    until curl -fsS -o /dev/null "$url" 2>/dev/null; do
        sleep 5
        waited=$((waited + 5))
        [ "$waited" -lt "$limit" ] || return 1
    done
}

start_server() {
    say "6. Building and starting (the first time takes 10–20 minutes)"
    "${DOCKER[@]}" compose up -d --build --force-recreate
    info "Waiting for the backend…"
    wait_for http://localhost:8000/health 600 \
        || die "the backend didn't start. See what it says: ${DOCKER[*]} compose logs backend"
    info "Waiting for the web page (it builds itself the first time)…"
    wait_for http://localhost:3000 1200 \
        || die "the web page didn't start. See what it says: ${DOCKER[*]} compose logs frontend"
}

print_summary() {
    local code accel admin_code
    code=$("${DOCKER[@]}" compose logs --no-color backend 2>/dev/null \
        | sed -n 's/.*setup code: \([A-Za-z0-9]*\).*/\1/p' | tail -n 1)
    # An administrator without a PIN (left by an early test version) is
    # asked for this code to set one; the backend words that line differently.
    admin_code=$("${DOCKER[@]}" compose logs --no-color backend 2>/dev/null \
        | sed -n 's/.*setup code with a new PIN: \([A-Za-z0-9]*\).*/\1/p' | tail -n 1)
    accel=$(curl -fsS http://localhost:8000/health 2>/dev/null | sed -n 's/.*"transcode_hw_accel": *"\([^"]*\)".*/\1/p')

    say "Done. The media server is running."
    info "On this computer:   http://localhost:3000"
    if [ "$(env_get BIND_ADDRESS)" = 0.0.0.0 ] && [ -n "$LAN_ADDRESS" ]; then
        info "At home:            http://$LAN_ADDRESS:3000"
        info "                    (give this computer a fixed address in your router)"
    fi
    if [ -n "$TAILSCALE_NAME" ]; then
        info "Away from home:     https://$TAILSCALE_NAME"
    fi
    info "Video conversion:   ${accel:-unknown}"
    if [ -n "$code" ]; then
        printf '\n    \033[1mSetup code for the first (administrator) account: %s\033[0m\n' "$code"
        info "Open the page, create your account, and type this code when asked."
        info "(A new code is made each time the backend restarts.)"
    elif [ -n "$admin_code" ]; then
        printf '\n    \033[1mSetup code for the administrator to set a PIN: %s\033[0m\n' "$admin_code"
        info "The administrator's profile has no PIN yet: tap it on the page and enter this code."
    else
        info "Accounts already exist: just sign in."
    fi
    printf '\n'
    info "Keep a copy of .env in your password manager (backups need its password)."
    if [ "$PLATFORM" = wsl ]; then
        info "Docker Desktop must be running (set it to start when you sign in to Windows)."
    fi
    info "Everyday commands (run in this folder; on Fedora use sudo docker until you log in again):"
    info "  stop: docker compose down     start: docker compose up -d"
    info "  update: git pull && ./install.sh --yes"
}

# -------------------------------------------------------------- main ---

usage() { sed -n '2,/^$/p' "$0" | sed 's/^# \{0,1\}//'; }

main() {
    while [ $# -gt 0 ]; do
        case "$1" in
            --media) MEDIA_ARG=${2:?--media needs a folder}; shift ;;
            --media=*) MEDIA_ARG=${1#--media=} ;;
            --cpu) FORCE_CPU=1 ;;
            --tailscale) TAILSCALE_CHOICE=yes ;;
            --no-tailscale) TAILSCALE_CHOICE=no ;;
            --lan) LAN_CHOICE=yes ;;
            --no-lan) LAN_CHOICE=no ;;
            --yes | -y) ASSUME_YES=1 ;;
            --help | -h) usage; exit 0 ;;
            *) die "unknown option '$1' (see ./install.sh --help)" ;;
        esac
        shift
    done

    cd "$(dirname "$0")"
    [ -f docker-compose.yml ] || die "run this from the clean-homemedia folder."

    detect_platform
    case "$PLATFORM" in
        wsl) say "Installing in WSL on Windows, with Docker Desktop" ;;
        fedora) say "Installing on Fedora $FEDORA_VERSION" ;;
        orbstack-fedora) say "Installing in a Fedora $FEDORA_VERSION machine inside OrbStack (no graphics card here)" ;;
        mac) say "Installing on this Mac with OrbStack (no graphics card here)" ;;
        other-linux) say "Installing on Linux (not Fedora: Docker must already be installed)" ;;
    esac
    if [ "$PLATFORM" = wsl ]; then
        case "$(pwd -P)" in /mnt/[a-z]/*)
            warn "This folder is on a Windows drive, which makes the server slow to build and"
            warn "start. Better: clone it inside WSL (for example in ~/clean-homemedia)." ;;
        esac
    fi
    if [ "$PLATFORM" != mac ] && [ "$(id -u)" = 0 ]; then
        warn "Running as root. It works, but running as your normal user is better."
    fi

    install_docker
    install_nvidia
    write_settings
    make_backups_folder
    setup_tailscale
    start_server
    print_summary
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    main "$@"
fi
