# Quick Start Guide

Get up and running with ElasticUBA in 5 minutes.

## Prerequisites

- Python 3.8 or higher
- Access to Elasticsearch 8.x instance
- Azure sign-in logs indexed in Elasticsearch

## Step 1: Install Dependencies

```bash
# Clone the repository
git clone <your-repo-url>
cd ElasticUBA

# Install Python dependencies
pip install -r requirements.txt
```

## Step 2: Configure

```bash
# Copy example configuration
cp config.example.yaml config.local.yaml

# Edit with your settings
nano config.local.yaml  # or use your preferred editor
```

**Minimum required configuration:**

```yaml
elasticsearch:
  hosts:
    - "https://your-elasticsearch-host:9200"
  username: "your-username"
  password: "your-password"
  verify_certs: false  # Set to true in production with proper certs

indices:
  login_events:
    name: "your-azure-signin-index-*"
    fields:
      user:
        name: "user.name"  # Adjust to match your index
      source_ip:
        name: "source.ip"  # Adjust to match your index
      user_agent:
        name: "user_agent.original"  # Adjust to match your index
      timestamp:
        name: "@timestamp"
```

## Step 3: Test Configuration

```bash
python test_connection.py --config config.local.yaml
```

This will verify:
- ✓ Elasticsearch connection
- ✓ Index access
- ✓ Field mappings

## Step 4: Build Baselines

Build baseline profiles for all users (this may take 10-30 minutes for 100k users):

```bash
python uba_monitor.py --config config.local.yaml build-baselines
```

**Or** build baseline for a single user first to test:

```bash
python uba_monitor.py --config config.local.yaml build-baseline --user john@example.com
```

## Step 5: Detect Anomalies

Run anomaly detection:

```bash
python uba_monitor.py --config config.local.yaml detect
```

**Or** detect for a single user:

```bash
python uba_monitor.py --config config.local.yaml detect --user john@example.com
```

## Step 6: View Results

### View User Baseline

```bash
python uba_monitor.py --config config.local.yaml show-baseline --user john@example.com
```

### Check Alerts in Elasticsearch

```bash
# Using curl
curl -X GET "https://your-es:9200/uba-alerts/_search?pretty" \
  -u username:password

# Or use Kibana Discover
# Index pattern: uba-alerts
```

### Check Alerts in File

```bash
cat alerts.json | jq .
```

## Next Steps

### Schedule Regular Execution

**Using cron (Linux/Mac):**

```bash
# Edit crontab
crontab -e

# Add these lines:
# Build baselines weekly (Sunday 2 AM)
0 2 * * 0 cd /path/to/ElasticUBA && /usr/bin/python3 uba_monitor.py --config config.local.yaml build-baselines >> /var/log/elasticuba-baseline.log 2>&1

# Detect anomalies hourly
0 * * * * cd /path/to/ElasticUBA && /usr/bin/python3 uba_monitor.py --config config.local.yaml detect >> /var/log/elasticuba-detect.log 2>&1
```

**Using systemd (Linux):**

See `elasticuba-detect.service` and `elasticuba-detect.timer` for systemd setup.

**Using Docker:**

```bash
# Build baseline
docker-compose run --rm elasticuba python uba_monitor.py build-baselines

# Detect anomalies
docker-compose run --rm elasticuba python uba_monitor.py detect
```

### Create Kibana Dashboard

1. Create index pattern for `uba-alerts`
2. Create visualizations:
   - Anomalies by severity
   - Anomalies by type
   - Anomalies by user
   - Timeline of anomalies
3. Set up alerts in Kibana based on severity

### Tune Detection

Adjust thresholds in `config.local.yaml`:

```yaml
detection:
  thresholds:
    new_ip:
      severity: "high"  # Increase from "medium"

    rare_ip:
      min_occurrence_threshold: 0.02  # More sensitive (was 0.05)
```

## Common Issues

### "No baseline found for user"

Build baselines first:
```bash
python uba_monitor.py build-baselines
```

### "Connection failed"

- Check Elasticsearch URL and credentials
- Verify network connectivity
- Check SSL/TLS settings

### "Field not found"

- Run `python test_connection.py` to see actual document structure
- Update field mappings in config to match your index

### "No anomalies detected"

- Check if baseline exists for users
- Verify recent activity in analysis window
- Review detection thresholds (may be too strict)

## Performance Tips

For 100k+ users:

1. **Increase batch size** (if ES can handle it):
   ```yaml
   performance:
     user_batch_size: 2000
     concurrent_requests: 10
   ```

2. **Enable caching**:
   ```yaml
   performance:
     cache_baselines: true
     cache_ttl: 7200
   ```

3. **Run during off-peak hours** for baseline building

4. **Use SSD-backed Elasticsearch** for better performance

## Getting Help

- Run with DEBUG logging:
  ```yaml
  logging:
    level: "DEBUG"
  ```

- Check logs:
  ```bash
  tail -f uba_monitor.log
  ```

- Open an issue on GitHub with:
  - Configuration (sanitized)
  - Error messages
  - Elasticsearch version
  - Python version
