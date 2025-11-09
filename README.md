# ElasticUBA - User Behavior Analytics for Elasticsearch

A flexible, efficient Python-based User Behavior Analytics (UBA) solution for monitoring Azure login activity in Elasticsearch. Designed to work with Elasticsearch free tier (without ML features) and handle large-scale deployments (100,000+ users).

## Features

- **Efficient Processing**: Uses Elasticsearch composite aggregations to handle 100k+ users
- **Baseline Learning**: Automatically builds normal behavior profiles for each user
- **Anomaly Detection**: Detects unusual login patterns including:
  - New IP addresses
  - Rare IP addresses
  - New user agents
  - New geographic locations
  - Multiple IPs in short time window (impossible travel)
- **Flexible Configuration**: YAML-based configuration for field mappings and detection thresholds
- **Scalable**: Concurrent processing with configurable batch sizes
- **Multiple Outputs**: Alerts to Elasticsearch, file, and console

## Requirements

- Python 3.8+
- Elasticsearch 8.x (free tier compatible)
- Azure sign-in logs indexed in Elasticsearch

## Installation

1. Clone the repository:
```bash
git clone <repository-url>
cd ElasticUBA
```

2. Install dependencies:
```bash
pip install -r requirements.txt
```

3. Configure your Elasticsearch connection and field mappings:
```bash
cp config.yaml config.local.yaml
# Edit config.local.yaml with your settings
```

## Configuration

The `config.yaml` file provides extensive configuration options:

### Elasticsearch Connection

```yaml
elasticsearch:
  hosts:
    - "https://localhost:9200"
  username: "elastic"
  password: "changeme"
  verify_certs: true
```

### Field Mappings

Map the tool to your Elasticsearch index structure:

```yaml
indices:
  login_events:
    name: "azure-signin-logs-*"
    fields:
      user:
        name: "user.name"        # Your user field path
        type: "keyword"          # keyword or text.keyword
      source_ip:
        name: "source.ip"        # Your IP field path
        type: "keyword"
      user_agent:
        name: "user_agent.original"
        type: "keyword"
      timestamp:
        name: "@timestamp"
        type: "date"
```

### Detection Thresholds

Customize detection sensitivity:

```yaml
detection:
  thresholds:
    new_ip:
      enabled: true
      severity: "medium"

    rare_ip:
      enabled: true
      severity: "low"
      min_occurrence_threshold: 0.05  # 5% threshold

    multiple_ips_short_window:
      enabled: true
      severity: "high"
      time_window_minutes: 30
      min_ip_count: 3
```

### Performance Tuning

Optimize for your environment:

```yaml
performance:
  user_batch_size: 1000          # Users per batch
  concurrent_requests: 5         # Concurrent ES requests
  scroll_size: 1000              # Pagination size
  cache_baselines: true          # Enable baseline caching
  cache_ttl: 3600               # Cache TTL in seconds
```

## Usage

### 1. Build Baselines

First, build baseline profiles for all users based on historical data (default: 30 days):

```bash
python uba_monitor.py build-baselines
```

Force rebuild all baselines:

```bash
python uba_monitor.py build-baselines --force
```

Build baseline for a specific user:

```bash
python uba_monitor.py build-baseline --user john@example.com
```

### 2. Detect Anomalies

Detect anomalies for all active users:

```bash
python uba_monitor.py detect
```

Detect anomalies for a specific user:

```bash
python uba_monitor.py detect --user john@example.com
```

### 3. View Baselines

Show baseline for a specific user:

```bash
python uba_monitor.py show-baseline --user john@example.com
```

Show baseline statistics:

```bash
python uba_monitor.py stats
```

### 4. Use Custom Configuration

```bash
python uba_monitor.py --config config.local.yaml detect
```

## How It Works

### Baseline Building

1. **Historical Analysis**: Analyzes login events over a configurable learning period (default: 30 days)
2. **Profile Creation**: For each user, creates a profile containing:
   - Known IP addresses with usage frequency
   - Known user agents with usage frequency
   - Known geographic locations (if available)
   - First/last seen timestamps
3. **Storage**: Baselines stored in Elasticsearch for fast retrieval
4. **Caching**: In-memory caching for frequently accessed baselines

### Anomaly Detection

1. **Recent Activity**: Analyzes login events from recent time window (default: 1 hour)
2. **Comparison**: Compares each event against user's baseline
3. **Detection**: Identifies deviations based on configured thresholds
4. **Alerting**: Generates alerts with full context and stores them

### Efficiency for Large Scale

- **Composite Aggregations**: Efficiently paginates through 100k+ users
- **Batch Processing**: Processes users in configurable batches
- **Concurrent Requests**: Parallel processing of multiple users
- **Smart Caching**: Reduces Elasticsearch queries
- **Targeted Queries**: Only analyzes users with recent activity

## Architecture

```
uba_monitor.py              Main orchestrator
├── elasticsearch_client.py  Efficient ES queries
├── baseline_builder.py      Baseline management
└── anomaly_detector.py      Anomaly detection logic
```

### Key Components

**ElasticsearchUBAClient**: Handles all Elasticsearch operations with optimized queries
- Composite aggregation for user enumeration
- Efficient baseline data retrieval
- Index management for baselines and alerts

**BaselineBuilder**: Manages user behavior baselines
- Parallel baseline building
- Baseline caching
- Automatic rebuild scheduling

**AnomalyDetector**: Implements detection logic
- Multiple detection algorithms
- Configurable thresholds
- Whitelist support

## Performance Considerations

### For 100,000 Users

**Baseline Building** (one-time or periodic):
- Time: ~10-30 minutes (depends on ES performance and data volume)
- Strategy: Run during off-peak hours
- Frequency: Weekly or bi-weekly

**Anomaly Detection** (continuous):
- Time: ~2-5 minutes per run (analyzing active users only)
- Strategy: Run every hour or as needed
- Resource usage: Minimal (uses aggregations, not full scans)

### Optimization Tips

1. **Adjust batch sizes**: Increase `user_batch_size` for faster processing
2. **Tune concurrency**: Increase `concurrent_requests` if ES can handle it
3. **Enable caching**: Keep `cache_baselines: true` for better performance
4. **Filter wisely**: Use `successful_logins_only: true` to reduce data volume
5. **Limit lookback**: Reduce `learning_period_days` if you have very active users

## Example Alert Output

```json
{
  "timestamp": "2025-11-09T22:00:00Z",
  "event_timestamp": "2025-11-09T21:55:30Z",
  "username": "john@example.com",
  "anomaly_type": "new_ip",
  "severity": "medium",
  "description": "Login from new IP address: 203.0.113.45",
  "details": {
    "new_ip": "203.0.113.45",
    "known_ips": ["192.0.2.1", "192.0.2.50"]
  },
  "baseline_context": {
    "total_events": 1250,
    "known_ips_count": 2,
    "known_user_agents_count": 3
  }
}
```

## Scheduled Execution

### Using Cron (Linux/Mac)

Build baselines weekly:
```cron
0 2 * * 0 cd /path/to/ElasticUBA && python uba_monitor.py build-baselines
```

Detect anomalies hourly:
```cron
0 * * * * cd /path/to/ElasticUBA && python uba_monitor.py detect
```

### Using Windows Task Scheduler

Create tasks to run `uba_monitor.py` with appropriate commands.

## Field Mapping Examples

### Azure Sign-in Logs (ECS Format)

```yaml
fields:
  user:
    name: "user.name"
    type: "keyword"
  source_ip:
    name: "source.ip"
    type: "keyword"
  user_agent:
    name: "user_agent.original"
    type: "keyword"
  timestamp:
    name: "@timestamp"
    type: "date"
  geo_country:
    name: "source.geo.country_name"
    type: "keyword"
    enabled: true
  result:
    name: "event.outcome"
    type: "keyword"
    enabled: true
    success_values: ["success"]
```

### Azure Sign-in Logs (Raw Format)

```yaml
fields:
  user:
    name: "properties.userPrincipalName"
    type: "keyword"
  source_ip:
    name: "properties.ipAddress"
    type: "keyword"
  user_agent:
    name: "properties.userAgent"
    type: "keyword"
  timestamp:
    name: "time"
    type: "date"
  geo_country:
    name: "properties.location.countryOrRegion"
    type: "keyword"
    enabled: true
  result:
    name: "properties.status.errorCode"
    type: "keyword"
    enabled: true
    success_values: ["0"]
```

## Troubleshooting

### Connection Issues

- Verify Elasticsearch is accessible
- Check authentication credentials
- Verify SSL/TLS settings
- Check network connectivity

### No Anomalies Detected

- Verify users have sufficient baseline data (check `min_events`)
- Verify recent activity exists in analysis window
- Check if users/IPs are whitelisted
- Review detection thresholds (may be too permissive)

### Performance Issues

- Reduce `concurrent_requests` if ES is overloaded
- Reduce `user_batch_size` for lower memory usage
- Increase `cache_ttl` to reduce ES queries
- Consider running baseline builds during off-peak hours

### Field Mapping Errors

- Verify field names match your index structure
- Check field types (keyword vs text.keyword)
- Use Kibana Dev Tools to inspect document structure
- Enable DEBUG logging to see actual queries

## Advanced Usage

### Whitelisting

Exclude known IPs, user agents, or users from detection:

```yaml
detection:
  whitelist:
    ips:
      - "192.0.2.0/24"  # Corporate network
      - "203.0.113.100"  # Known proxy
    user_agents:
      - "HealthCheck/1.0"
    users:
      - "service-account@example.com"
```

### Custom Severity Levels

Adjust severity for different anomaly types:

```yaml
detection:
  thresholds:
    new_country:
      enabled: true
      severity: "critical"  # High priority for new countries

    rare_ip:
      enabled: true
      severity: "low"  # Low priority for rare IPs
```

## Contributing

Contributions welcome! Please submit pull requests or open issues for bugs and feature requests.

## License

[Add your license here]

## Support

For issues and questions, please open a GitHub issue or contact [your contact info].
