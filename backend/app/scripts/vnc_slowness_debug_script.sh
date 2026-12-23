#!/bin/bash
###### Start Safe Header ######
# Developed by: Tomer Malka Pinto
# Purpose: This script is used to debug VNC slowness issues on a Linux system.
# Date: 26/10/2026
# Version: 1.0.0
###### End Safe Header ########

CPU_USAGE_THRESHOLD=70
MEMORY_USAGE_THRESHOLD=70
PING_THRESHOLD=100
DISK_USAGE_THRESHOLD=80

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

# Function to check CPU usage
check_cpu_usage() {
    CPU_USAGE=$(top -bn1 | grep "Cpu(s)" | awk '{print $2 + $4}')
    if (( $(echo "$CPU_USAGE > $CPU_USAGE_THRESHOLD" | bc -l) )); then
        echo "High CPU usage detected: $CPU_USAGE%"
        astera_change "Check CPU usage" "CPU" "info" "High CPU usage detected: $CPU_USAGE%"
    else
        echo "CPU usage is normal: $CPU_USAGE%"
        astera_change "Check CPU usage" "CPU" "info" "Normal: $CPU_USAGE%"
    fi
}

# Function to check memory usage
check_memory_usage() {
    MEMORY_USAGE=$(free | grep Mem | awk '{print $3/$2 * 100}')
    if (( $(echo "$MEMORY_USAGE > $MEMORY_USAGE_THRESHOLD" | bc -l) )); then
        echo "High memory usage detected: $MEMORY_USAGE%"
        astera_change "Check memory usage" "Memory" "info" "High memory usage detected: $MEMORY_USAGE%"
    else
        echo "Memory usage is normal: $MEMORY_USAGE%"
        astera_change "Check memory usage" "Memory" "info" "Normal: $MEMORY_USAGE%"
    fi
}  

# Function for terminating unused processes
terminate_unused_processes() {
    UNUSED_PROCESSES=$(ps -eo pid,etime,cmd --sort=etime | awk '$2 ~ /[0-9]+-[0-9]+:[0-9]+/ {print $1}')
    for PID in $UNUSED_PROCESSES; do
        kill -9 $PID
        echo "Terminated unused process with PID: $PID"
    done
}

# Function to check VNC server status
check_vnc_status() {
    VNC_STATUS=$(systemctl is-active vncserver)
    if [ "$VNC_STATUS" != "active" ]; then
        echo "VNC server is not running. Current status: $VNC_STATUS"
        astera_change "Check VNC server" "vncserver" "info" "Not running. Current status: $VNC_STATUS"
    else
        echo "VNC server is running."
        astera_change "Check VNC server" "vncserver" "info" "Running"
    fi
}   

# Function to check network latency
check_network_latency() {
    PING_RESULT=$(ping -c 4 google.com | tail -1 | awk '{print $4}' | cut -d '/' -f 2)
    if (( $(echo "$PING_RESULT > $PING_THRESHOLD" | bc -l) )); then
        echo "High network latency detected: $PING_RESULT ms"
        astera_change "Check network latency" "google.com" "info" "High latency detected: $PING_RESULT ms"
    else
        echo "Network latency is normal: $PING_RESULT ms"
        astera_change "Check network latency" "google.com" "info" "Normal: $PING_RESULT ms"
    fi
}

# Function to check disk I/O
check_disk_io() {
    DISK_IO=$(iostat -dx | awk 'NR>3 {print $1, $14}' | sort -k2 -nr | head -n 1)
    echo "Disk I/O status: $DISK_IO"
    astera_change "Check disk I/O" "Disk" "info" "$DISK_IO"
} 

# Function to check for disk space issues
check_disk_space() {
    DISK_USAGE=$(df -h / | awk 'NR==2 {print $5}' | sed 's/%//')
    if (( DISK_USAGE > $DISK_USAGE_THRESHOLD )); then
        echo "High disk usage detected: $DISK_USAGE%"
        astera_change "Check disk space" "/" "info" "High disk usage detected: $DISK_USAGE%"
    else
        echo "Disk usage is normal: $DISK_USAGE%"
        astera_change "Check disk space" "/" "info" "Normal: $DISK_USAGE%"
    fi
}

# Function to delete old VNC log files
delete_old_vnc_logs() {
    LOG_DIR="/var/log/vnc"
    echo "are you sure you want to delete VNC log files older than 100 days? (y/n)"
    read -r CONFIRMATION
    if [ "$CONFIRMATION" != "y" ]; then
        echo "Aborting deletion of old VNC log files."
        astera_change "Delete old VNC logs" "$LOG_DIR" "skipped" "Not confirmed; no files deleted"
        return
    fi
    if [ -d "$LOG_DIR" ]; then
        find "$LOG_DIR" -type f -name "*.log" -mtime +100 -delete
        echo "Deleted old VNC log files older than 100 days."
        astera_change "Delete old VNC logs" "$LOG_DIR" "applied" "Deleted log files older than 100 days"
    else
        astera_change "Delete old VNC logs" "$LOG_DIR" "skipped" "Directory not found"
    fi
}

# Function to delete logs that are more then 1GB
delete_large_logs() {
    LOG_DIR="/var/log"
    echo "are you sure you want to delete log files larger than 1GB? (y/n)"
    read -r CONFIRMATION
    if [ "$CONFIRMATION" != "y" ]; then
        echo "Aborting deletion of large log files."
        astera_change "Delete large logs" "$LOG_DIR" "skipped" "Not confirmed; no files deleted"
        return
    fi
    find "$LOG_DIR" -type f -size +1G -delete
    echo "Deleted log files larger than 1GB."
    astera_change "Delete large logs" "$LOG_DIR" "applied" "Deleted log files larger than 1GB"
}   

# Function to check for any other potential issues
check_other_issues() {
    # Placeholder for additional checks (e.g., logs, processes)
    echo "Checking for other potential issues..."
    # Example: Check for high load average
    LOAD_AVERAGE=$(uptime | awk -F'load average:' '{ print $2 }' | cut -d, -f1)
    if (( $(echo "$LOAD_AVERAGE > 2.0" | bc -l) )); then
        echo "High load average detected: $LOAD_AVERAGE"
        astera_change "Check load average" "System" "info" "High load average detected: $LOAD_AVERAGE"
    else
        echo "Load average is normal: $LOAD_AVERAGE"
        astera_change "Check load average" "System" "info" "Normal: $LOAD_AVERAGE"
    fi
}

# Function to show the status of VNC server recources after the checks
check_vnc_resources() {
    VNC_CPU_USAGE=$(top -bn1 | grep "Cpu(s)" | awk '{print $2 + $4}')
    echo "VNC server cpu resource usage:"
    echo "$VNC_CPU_USAGE"
    VNC_MEMORY_USAGE=$(free | grep Mem | awk '{print $3/$2 * 100}')
    echo "VNC server memory resource usage:"
    echo "$VNC_MEMORY_USAGE"
    VNC_DISK_USAGE=$(df -h / | awk 'NR==2 {print $5}' | sed 's/%//')
    echo "VNC server disk resource usage:"
    echo "$VNC_DISK_USAGE"
    VNC_DISK_IO=$(iostat -dx | awk 'NR>3 {print $1, $14}' | sort -k2 -nr | head -n 1)
    echo "VNC server disk I/O status:"
    echo "$VNC_DISK_IO"
}

# Main script execution
echo "Starting VNC slowness debug script..."
astera_progress 0 "Starting"
check_cpu_usage
astera_progress 12 "Checked CPU usage"
check_memory_usage
astera_progress 25 "Checked memory usage"
check_other_issues
astera_progress 37 "Checked load average"
check_vnc_status
astera_progress 50 "Checked VNC server"
check_network_latency
astera_progress 62 "Checked network latency"
check_disk_io
astera_progress 74 "Checked disk I/O"
check_disk_space
astera_progress 85 "Checked disk space"
delete_old_vnc_logs
astera_progress 91 "Old VNC logs step finished"
delete_large_logs
astera_progress 95 "Large logs step finished"

echo "VNC server resource usage after checks:"
check_vnc_resources
echo "VNC slowness debug script completed."
astera_progress 99 "Diagnostics finished" "Diagnostics finished. Review the check results for any high usage warnings."
echo "Please review the above output, if the issue persists, please try to reboot the VM and check if the issue still exists. If the issue persists, please try to teminate the VM and create a new one. If the issue still persists, please contact support for further assistance."

