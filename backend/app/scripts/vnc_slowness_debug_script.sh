#!/bin/bash
###### Start Safe Header ######
# Developed by: Tomer Malka Pinto
# Purpose: Diagnose a slow or stuck VNC VM over SSH and apply safe fixes.
#          It never kills processes, closes sessions or deletes files, and needs no sudo.
# Date: 26/10/2026
# Version: 2.0.0
###### End Safe Header ########

CPU_USAGE_THRESHOLD=70
MEMORY_USAGE_THRESHOLD=70
PING_THRESHOLD=100
DISK_USAGE_THRESHOLD=80
BUSY_PROCESS_THRESHOLD=50

# Matched against process names, which Linux cuts to 15 characters.
VNC_SERVERS='^(Xvnc|Xtigervnc|Xtightvnc|Xrealvnc|x11vnc|vncserver-x11)'
INDEXERS='^(tracker-|baloo|zeitgeist|updatedb)'
# Slowing these down would make the session itself slower.
PROTECTED='^(X|vnc|x11vnc|gnome|kwin|plasma|ksmserver|xfce|xfwm|xfdesktop|mate|marco|cinnamon|mutter|metacity|openbox|fvwm|i3|konsole|xterm|terminator|tilix|sshd|bash|tcsh|csh|zsh|sh$|tmux|screen|systemd|dbus|ibus|pulseaudio|pipewire|wireplumber)'

# Progress/change reporting for the app UI (no-op outside the app)
astera_escape() { printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'; }
astera_progress() {
    if [ "$ASTERA_PROGRESS" = "1" ]; then
        if [ -n "$3" ]; then
            SUMMARY_JSON="\"$(astera_escape "$3")\""
        else
            SUMMARY_JSON="null"
        fi
        printf '\nASTERA_PROGRESS:{"progress":%s,"phase":"%s","summary":%s}\n' \
            "$1" "$(astera_escape "$2")" "$SUMMARY_JSON"
    fi
}
astera_change() {
    if [ "$ASTERA_PROGRESS" = "1" ]; then
        printf '\nASTERA_CHANGE:{"action":"%s","target":"%s","status":"%s","detail":"%s"}\n' \
            "$(astera_escape "$1")" "$(astera_escape "$2")" "$3" "$(astera_escape "$4")"
    fi
}

###### Functions below this line run on the VNC VM ######

report_check() {
    echo "$1 ($2): $3"
    astera_change "$1" "$2" "info" "$3"
}

warn() {
    WARNINGS=$((WARNINGS + 1))
    report_check "$1" "$2" "WARNING - $3"
}

check_vnc_status() {
    local servers
    servers=$(ps -eo user=,pid=,comm= | awk -v re="$VNC_SERVERS" '$3 ~ re {print $3 " (user " $1 ", PID " $2 ")"}')
    if [ -n "$servers" ]; then
        report_check "Check VNC server" "VNC" "Running: $(echo "$servers" | paste -sd ';' -)"
    else
        warn "Check VNC server" "VNC" "No VNC server process found on this VM"
    fi
}

cpu_times() { awk '/^cpu / {total = 0; for (i = 2; i <= 9; i++) total += $i; print total, $5 + $6}' /proc/stat; }

check_cpu_usage() {
    local first second usage
    first=$(cpu_times)
    sleep 2
    second=$(cpu_times)
    usage=$(echo "$first $second" | awk '{t = $3 - $1; printf "%d", t ? 100 * (t - ($4 - $2)) / t : 0}')
    if [ "$usage" -gt "$CPU_USAGE_THRESHOLD" ]; then
        warn "Check CPU usage" "CPU" "High: $usage%"
    else
        report_check "Check CPU usage" "CPU" "Normal: $usage%"
    fi
}

check_memory_usage() {
    local usage swap
    usage=$(awk '/^MemTotal:/ {t = $2} /^MemAvailable:/ {a = $2} END {printf "%d", 100 * (t - a) / t}' /proc/meminfo)
    swap=$(awk '/^SwapTotal:/ {t = $2} /^SwapFree:/ {f = $2} END {printf "%d", t ? 100 * (t - f) / t : 0}' /proc/meminfo)
    if [ "$usage" -gt "$MEMORY_USAGE_THRESHOLD" ]; then
        warn "Check memory usage" "Memory" "High: $usage% (swap used $swap%)"
    else
        report_check "Check memory usage" "Memory" "Normal: $usage% (swap used $swap%)"
    fi
}

check_load() {
    local load cores
    load=$(cut -d ' ' -f 1 /proc/loadavg)
    cores=$(nproc)
    if awk -v l="$load" -v c="$cores" 'BEGIN {exit !(l > c)}'; then
        warn "Check load average" "System" "High: $load on $cores CPUs"
    else
        report_check "Check load average" "System" "Normal: $load on $cores CPUs"
    fi
}

# A full or unresponsive home or /tmp is a common reason for a frozen desktop.
check_disk_space() {
    local path usage
    for path in "$HOME" /tmp /; do
        usage=$(timeout 20 df -P "$path" 2>/dev/null | awk 'NR == 2 {sub("%", "", $5); print $5}')
        if [ -z "$usage" ]; then
            warn "Check disk space" "$path" "No answer within 20s (hung network storage?)"
        elif [ "$usage" -gt "$DISK_USAGE_THRESHOLD" ]; then
            warn "Check disk space" "$path" "High: $usage% used"
        else
            report_check "Check disk space" "$path" "Normal: $usage% used"
        fi
    done
}

check_blocked_processes() {
    local blocked
    blocked=$(ps -eo stat=,comm= | awk '$1 ~ /^D/ {print $2}' | sort | uniq -c | awk '{print $2 " x" $1}' | paste -sd ',' -)
    if [ -n "$blocked" ]; then
        warn "Check disk I/O" "Processes" "Waiting on disk or network storage: $blocked"
    else
        report_check "Check disk I/O" "Processes" "No processes are stuck waiting on storage"
    fi
}

check_network_latency() {
    local rtt
    rtt=$(ss -tin state established '( sport >= :5900 and sport <= :5999 )' 2>/dev/null |
        grep -o ' rtt:[0-9.]*' | cut -d : -f 2 | sort -nr | head -n 1)
    if [ -z "$rtt" ]; then
        report_check "Check network latency" "VNC connection" "No connected VNC viewer to measure"
    elif awk -v r="$rtt" -v max="$PING_THRESHOLD" 'BEGIN {exit !(r > max)}'; then
        warn "Check network latency" "VNC connection" "High: $rtt ms between the VM and the viewer"
    else
        report_check "Check network latency" "VNC connection" "Normal: $rtt ms"
    fi
}

show_top_processes() {
    echo "Top processes by CPU:"
    ps -eo user,pid,pcpu,pmem,comm --sort=-pcpu | head -n 6
    echo "Top processes by memory:"
    ps -eo user,pid,pcpu,pmem,comm --sort=-pmem | head -n 6
}

# Prints "PID NICE CPU NAME" for this user's processes, measured over the last 2 seconds.
own_processes() {
    COLUMNS=200 LC_ALL=C top -b -n 2 -d 2 -u "$(id -un)" 2>/dev/null | awk '
        $1 == "PID" {sample++; for (i = 1; i <= NF; i++) {if ($i == "NI") n = i; if ($i == "%CPU") c = i}; next}
        sample == 2 && $1 ~ /^[0-9]+$/ {print $1, $n, int($c), $NF}'
}

# Lowering priority keeps the process running; it just yields to the desktop.
lower_priority() {
    local pid=$1 level=$2 detail=$3 name=$4
    if [ "$APPLY_FIXES" != "y" ]; then
        echo "Would lower the priority of $name (PID $pid): $detail"
        astera_change "Lower process priority" "$name (PID $pid)" "preview" "$detail"
    elif renice -n "$level" -p $(ls "/proc/$pid/task" 2>/dev/null) >/dev/null 2>&1; then
        echo "Lowered the priority of $name (PID $pid): $detail"
        astera_change "Lower process priority" "$name (PID $pid)" "applied" "$detail"
    else
        echo "Could not lower the priority of $name (PID $pid)"
        astera_change "Lower process priority" "$name (PID $pid)" "skipped" "Process ended or not permitted"
    fi
}

calm_busy_processes() {
    local pid nice cpu name found=0
    while read -r pid nice cpu name; do
        [ "$pid" = "$$" ] && continue
        if [[ $name =~ $INDEXERS ]]; then
            [ "$nice" -ge 19 ] 2>/dev/null && continue
            [ "$APPLY_FIXES" = "y" ] && ionice -c 3 -p "$pid" 2>/dev/null
            lower_priority "$pid" 19 "Background file indexer" "$name"
        elif [ "$cpu" -ge "$BUSY_PROCESS_THRESHOLD" ] && ! [[ $name =~ $PROTECTED ]] && [ "$nice" -lt 10 ] 2>/dev/null; then
            lower_priority "$pid" 10 "Using $cpu% CPU" "$name"
        else
            continue
        fi
        found=1
    done < <(own_processes)
    [ "$found" = 1 ] || echo "None of your processes need their priority lowered."
}

# Reads a variable from the running desktop session, so settings reach that session.
session_env() {
    local pid=$1 name=$2
    tr '\0' '\n' < "/proc/$pid/environ" 2>/dev/null | sed -n "s/^$name=//p" | head -n 1
}

turn_off() {
    local label=$1 current=$2 undo=$3
    shift 3
    if [ "$current" = "false" ]; then
        report_check "Reduce desktop effects" "$label" "Already off"
    elif [ "$APPLY_FIXES" != "y" ]; then
        echo "Would turn off $label"
        astera_change "Reduce desktop effects" "$label" "preview" "Would turn off"
    elif "$@" >/dev/null 2>&1; then
        echo "Turned off $label. To undo, run on the VM: $undo"
        astera_change "Reduce desktop effects" "$label" "applied" "Turned off. To undo: $undo"
    else
        echo "Could not turn off $label"
        astera_change "Reduce desktop effects" "$label" "skipped" "The desktop did not accept the change"
    fi
}

reduce_desktop_effects() {
    local process pid bus found=0 schema key
    for process in gnome-shell gnome-session-b xfce4-session mate-session plasmashell; do
        pid=$(pgrep -u "$(id -u)" -x "$process" | head -n 1)
        [ -n "$pid" ] || continue
        bus=$(session_env "$pid" DBUS_SESSION_BUS_ADDRESS)
        [ -n "$bus" ] || continue
        export DBUS_SESSION_BUS_ADDRESS="$bus"
        export DISPLAY="$(session_env "$pid" DISPLAY)"
        found=1
        case $process in
            gnome-shell | gnome-session-b | mate-session)
                schema=org.gnome.desktop.interface key=enable-animations
                [ "$process" = mate-session ] && schema=org.mate.Marco.general key=compositing-manager
                turn_off "desktop animations/compositing" "$(gsettings get $schema $key 2>/dev/null)" \
                    "gsettings set $schema $key true" gsettings set $schema $key false
                ;;
            xfce4-session)
                turn_off "window compositing" "$(xfconf-query -c xfwm4 -p /general/use_compositing 2>/dev/null)" \
                    "xfconf-query -c xfwm4 -p /general/use_compositing -s true" \
                    xfconf-query -c xfwm4 -p /general/use_compositing -s false
                ;;
            plasmashell)
                turn_off "window compositing" "" "press Alt+Shift+F12" \
                    qdbus org.kde.KWin /Compositor org.kde.kwin.Compositing.suspend
                ;;
        esac
        break
    done
    [ "$found" = 1 ] || echo "No supported desktop (GNOME, Xfce, MATE, KDE) found for your user."
}

remote_main() {
    # Run the diagnostics themselves at low priority so the desktop stays responsive.
    renice -n 10 -p $$ >/dev/null 2>&1
    WARNINGS=0
    echo "Connected to $(hostname) as $(id -un)."
    astera_progress 15 "Checking VNC server"
    check_vnc_status
    astera_progress 25 "Checking CPU, memory and load"
    check_cpu_usage
    check_memory_usage
    check_load
    astera_progress 40 "Checking disk and storage"
    check_disk_space
    check_blocked_processes
    astera_progress 55 "Checking network latency"
    check_network_latency
    show_top_processes
    astera_progress 70 "Lowering the priority of busy background processes"
    calm_busy_processes
    astera_progress 85 "Reducing desktop effects"
    reduce_desktop_effects

    echo "No processes were killed, no session was closed and no files were deleted."
    echo "If the VM is still slow: close heavy applications yourself, free disk space, or ask an admin about other users' processes."
    local mode="Safe fixes applied where possible."
    [ "$APPLY_FIXES" = "y" ] || mode="Preview only: nothing was changed."
    astera_progress 99 "Finished" "Finished with $WARNINGS warning(s). $mode"
}

###### Functions below this line run where the app runs ######

valid_host() {
    [[ $1 =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]] || return 1
    # Digits and dots only means an IPv4 address, so it must be a complete one.
    if [[ $1 =~ ^[0-9.]+$ ]]; then
        local octet='(25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])'
        [[ $1 =~ ^($octet\.){3}$octet$ ]] || return 1
    fi
}

# Everything the VM needs, sent over SSH so nothing has to be installed or copied there.
remote_script() {
    local name
    for name in ASTERA_PROGRESS APPLY_FIXES CPU_USAGE_THRESHOLD MEMORY_USAGE_THRESHOLD PING_THRESHOLD \
        DISK_USAGE_THRESHOLD BUSY_PROCESS_THRESHOLD VNC_SERVERS INDEXERS PROTECTED; do
        printf '%s=%q\n' "$name" "${!name}"
    done
    declare -f astera_escape astera_progress astera_change report_check warn check_vnc_status cpu_times \
        check_cpu_usage check_memory_usage check_load check_disk_space check_blocked_processes \
        check_network_latency show_top_processes own_processes lower_priority calm_busy_processes \
        session_env turn_off reduce_desktop_effects remote_main
    echo 'remote_main </dev/null'
}

main() {
    astera_progress 0 "Reading inputs"
    [ -n "$VNC_HOST" ] || read -r -p "VNC VM IPv4 address or DNS name: " VNC_HOST
    [ -n "$VNC_USER" ] || read -r -p "SSH username: " VNC_USER
    [ -n "$VNC_PASSWORD" ] || { read -r -s -p "SSH password: " VNC_PASSWORD; echo; }
    APPLY_FIXES=${APPLY_FIXES:-y}

    if ! valid_host "$VNC_HOST"; then
        echo "Error: enter a valid IPv4 address or DNS name."
        return 1
    fi
    if ! [[ $VNC_USER =~ ^[A-Za-z0-9_][A-Za-z0-9._@-]*$ ]] || [ -z "$VNC_PASSWORD" ]; then
        echo "Error: enter a valid SSH username and password."
        return 1
    fi

    # ssh asks this helper for the password, which keeps it out of arguments and files.
    ASKPASS=$(mktemp) || return 1
    trap 'rm -f "$ASKPASS"' EXIT
    printf '%s\n' '#!/bin/sh' 'printf "%s\n" "$VNC_PASSWORD"' > "$ASKPASS"
    chmod 700 "$ASKPASS"
    export VNC_PASSWORD

    echo "Connecting to $VNC_HOST..."
    astera_progress 5 "Connecting to $VNC_HOST"
    remote_script | SSH_ASKPASS="$ASKPASS" SSH_ASKPASS_REQUIRE=force DISPLAY="${DISPLAY:-:0}" \
        ssh -T -l "$VNC_USER" \
        -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15 -o ServerAliveInterval=15 \
        -o PubkeyAuthentication=no -o PreferredAuthentications=password,keyboard-interactive \
        -o NumberOfPasswordPrompts=1 -- "$VNC_HOST" "exec /bin/bash -s"
    local status=$?
    if [ "$status" = 255 ]; then
        echo "Error: SSH connection to $VNC_HOST failed. Check the address, username, password and VPN."
    fi
    return "$status"
}

main
