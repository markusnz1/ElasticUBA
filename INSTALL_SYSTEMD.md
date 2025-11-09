# Installing ElasticUBA as a Systemd Service

This guide shows how to install ElasticUBA as a systemd service on Linux systems.

## Prerequisites

- Linux system with systemd (Ubuntu 16.04+, RHEL/CentOS 7+, Debian 8+, etc.)
- Root or sudo access
- Python 3.8+ installed

## Installation Steps

### 1. Create a dedicated user

```bash
sudo useradd -r -s /bin/false -d /opt/ElasticUBA elasticuba
```

### 2. Install ElasticUBA

```bash
# Create installation directory
sudo mkdir -p /opt/ElasticUBA
sudo chown elasticuba:elasticuba /opt/ElasticUBA

# Copy files
sudo cp -r * /opt/ElasticUBA/
sudo chown -R elasticuba:elasticuba /opt/ElasticUBA

# Install Python dependencies
sudo pip3 install -r /opt/ElasticUBA/requirements.txt
```

### 3. Configure

```bash
# Copy and edit configuration
sudo cp /opt/ElasticUBA/config.example.yaml /opt/ElasticUBA/config.local.yaml
sudo chown elasticuba:elasticuba /opt/ElasticUBA/config.local.yaml
sudo chmod 600 /opt/ElasticUBA/config.local.yaml  # Protect credentials

# Edit configuration
sudo nano /opt/ElasticUBA/config.local.yaml
```

### 4. Create log directories

```bash
sudo mkdir -p /opt/ElasticUBA/logs /opt/ElasticUBA/output
sudo chown elasticuba:elasticuba /opt/ElasticUBA/logs /opt/ElasticUBA/output
```

### 5. Install systemd service files

```bash
# Copy service files
sudo cp /opt/ElasticUBA/elasticuba-detect.service /etc/systemd/system/
sudo cp /opt/ElasticUBA/elasticuba-detect.timer /etc/systemd/system/
sudo cp /opt/ElasticUBA/elasticuba-baseline.service /etc/systemd/system/
sudo cp /opt/ElasticUBA/elasticuba-baseline.timer /etc/systemd/system/

# Reload systemd
sudo systemctl daemon-reload
```

### 6. Test the services

```bash
# Test detection service manually
sudo systemctl start elasticuba-detect.service

# Check status
sudo systemctl status elasticuba-detect.service

# View logs
sudo journalctl -u elasticuba-detect.service -n 50
```

### 7. Enable timers

```bash
# Enable and start the detection timer (runs hourly)
sudo systemctl enable elasticuba-detect.timer
sudo systemctl start elasticuba-detect.timer

# Enable and start the baseline timer (runs weekly)
sudo systemctl enable elasticuba-baseline.timer
sudo systemctl start elasticuba-baseline.timer
```

### 8. Verify timers

```bash
# List all timers
sudo systemctl list-timers

# You should see:
# elasticuba-detect.timer
# elasticuba-baseline.timer
```

## Managing the Services

### View service status

```bash
sudo systemctl status elasticuba-detect.timer
sudo systemctl status elasticuba-baseline.timer
```

### View logs

```bash
# Detection logs
sudo journalctl -u elasticuba-detect.service -f

# Baseline building logs
sudo journalctl -u elasticuba-baseline.service -f

# Last 100 lines
sudo journalctl -u elasticuba-detect.service -n 100
```

### Manual execution

```bash
# Run detection manually
sudo systemctl start elasticuba-detect.service

# Run baseline building manually
sudo systemctl start elasticuba-baseline.service
```

### Stop/Start timers

```bash
# Stop timer
sudo systemctl stop elasticuba-detect.timer

# Start timer
sudo systemctl start elasticuba-detect.timer
```

### Disable services

```bash
# Disable timers
sudo systemctl disable elasticuba-detect.timer
sudo systemctl disable elasticuba-baseline.timer

# Stop timers
sudo systemctl stop elasticuba-detect.timer
sudo systemctl stop elasticuba-baseline.timer
```

## Customizing Schedule

Edit the timer files to change schedule:

```bash
sudo nano /etc/systemd/system/elasticuba-detect.timer
```

**Examples:**

```ini
# Run every 30 minutes
OnCalendar=*:0/30

# Run every 6 hours
OnCalendar=0/6:00:00

# Run daily at 3 AM
OnCalendar=*-*-* 03:00:00

# Run on weekdays at 9 AM
OnCalendar=Mon-Fri *-*-* 09:00:00
```

After editing, reload and restart:

```bash
sudo systemctl daemon-reload
sudo systemctl restart elasticuba-detect.timer
```

## Log Rotation

Create logrotate configuration:

```bash
sudo nano /etc/logrotate.d/elasticuba
```

Add:

```
/opt/ElasticUBA/logs/*.log {
    daily
    missingok
    rotate 14
    compress
    delaycompress
    notifempty
    create 0640 elasticuba elasticuba
    sharedscripts
}

/opt/ElasticUBA/output/alerts.json {
    daily
    missingok
    rotate 30
    compress
    delaycompress
    notifempty
    create 0640 elasticuba elasticuba
}
```

## Monitoring

### Check if services are running on schedule

```bash
# View timer calendar
sudo systemctl show elasticuba-detect.timer | grep NextElapseUSecRealtime
```

### Set up alerts for failed runs

```bash
# Create monitoring script
sudo nano /opt/ElasticUBA/check_service.sh
```

Add:

```bash
#!/bin/bash
if systemctl is-failed --quiet elasticuba-detect.service; then
    echo "ElasticUBA detection failed!" | mail -s "ElasticUBA Alert" admin@example.com
fi
```

```bash
sudo chmod +x /opt/ElasticUBA/check_service.sh
```

Add to cron:
```bash
sudo crontab -e
# Add:
*/15 * * * * /opt/ElasticUBA/check_service.sh
```

## Troubleshooting

### Service fails to start

```bash
# Check permissions
sudo ls -la /opt/ElasticUBA/

# Check configuration
sudo -u elasticuba python3 /opt/ElasticUBA/test_connection.py --config /opt/ElasticUBA/config.local.yaml

# Check logs
sudo journalctl -u elasticuba-detect.service -n 100 --no-pager
```

### Connection issues

```bash
# Test as elasticuba user
sudo -u elasticuba python3 /opt/ElasticUBA/test_connection.py --config /opt/ElasticUBA/config.local.yaml
```

### Permission denied errors

```bash
# Fix ownership
sudo chown -R elasticuba:elasticuba /opt/ElasticUBA/

# Fix log directory
sudo chown -R elasticuba:elasticuba /opt/ElasticUBA/logs /opt/ElasticUBA/output
```

## Uninstallation

```bash
# Stop and disable timers
sudo systemctl stop elasticuba-detect.timer elasticuba-baseline.timer
sudo systemctl disable elasticuba-detect.timer elasticuba-baseline.timer

# Remove service files
sudo rm /etc/systemd/system/elasticuba-*.service
sudo rm /etc/systemd/system/elasticuba-*.timer

# Reload systemd
sudo systemctl daemon-reload

# Remove installation
sudo rm -rf /opt/ElasticUBA

# Remove user
sudo userdel elasticuba
```
