"""
Anomaly Detector for UBA
Detects unusual login behavior based on user baselines
"""

import logging
from typing import Dict, Any, List, Optional
from datetime import datetime, timedelta
from elasticsearch_client import ElasticsearchUBAClient
from baseline_builder import BaselineBuilder


class AnomalyDetector:
    """Detects anomalies in user login behavior"""

    def __init__(self,
                 es_client: ElasticsearchUBAClient,
                 baseline_builder: BaselineBuilder,
                 config: Dict[str, Any]):
        """
        Initialize anomaly detector

        Args:
            es_client: Elasticsearch client instance
            baseline_builder: Baseline builder instance
            config: Configuration dictionary
        """
        self.es_client = es_client
        self.baseline_builder = baseline_builder
        self.config = config
        self.logger = logging.getLogger(__name__)

        # Detection thresholds
        self.thresholds = config['detection']['thresholds']

    def detect_anomalies_for_user(self, username: str) -> List[Dict[str, Any]]:
        """
        Detect anomalies for a specific user

        Args:
            username: User identifier

        Returns:
            List of detected anomalies
        """
        anomalies = []

        # Check if user is whitelisted
        if self._is_whitelisted_user(username):
            self.logger.debug(f"User {username} is whitelisted, skipping")
            return anomalies

        # Get user's baseline
        baseline = self.baseline_builder.get_baseline(username)
        if baseline is None:
            self.logger.debug(f"No baseline found for {username}, skipping")
            return anomalies

        # Get recent events for analysis
        analysis_window = self.config['detection']['analysis_window_hours']
        recent_events = self.es_client.get_recent_events(
            username=username,
            hours=analysis_window
        )

        if not recent_events:
            self.logger.debug(f"No recent events for {username}")
            return anomalies

        # Run detection checks
        for event in recent_events:
            event_anomalies = self._analyze_event(event, baseline, username)
            anomalies.extend(event_anomalies)

        # Check for temporal anomalies (multiple IPs in short window)
        if self.thresholds['multiple_ips_short_window']['enabled']:
            temporal_anomalies = self._detect_temporal_anomalies(
                recent_events, baseline, username
            )
            anomalies.extend(temporal_anomalies)

        return anomalies

    def _analyze_event(self,
                      event: Dict[str, Any],
                      baseline: Dict[str, Any],
                      username: str) -> List[Dict[str, Any]]:
        """
        Analyze a single event for anomalies

        Args:
            event: Login event
            baseline: User's baseline
            username: User identifier

        Returns:
            List of anomalies detected in this event
        """
        anomalies = []

        # Extract event fields
        source_ip = self._get_field_value(event, self.config['indices']['login_events']['fields']['source_ip']['name'])
        user_agent = self._get_field_value(event, self.config['indices']['login_events']['fields']['user_agent']['name'])
        timestamp = self._get_field_value(event, self.config['indices']['login_events']['fields']['timestamp']['name'])

        # Get optional geo field
        geo_field = self.config['indices']['login_events']['fields'].get('geo_country', {})
        country = None
        if geo_field.get('enabled'):
            country = self._get_field_value(event, geo_field['name'])

        # Check for whitelisted IPs/UAs
        if self._is_whitelisted_ip(source_ip) or self._is_whitelisted_user_agent(user_agent):
            return anomalies

        # Detection 1: New IP address
        if self.thresholds['new_ip']['enabled']:
            if source_ip and source_ip not in baseline.get('ips', {}):
                anomaly = self._create_anomaly(
                    username=username,
                    anomaly_type='new_ip',
                    severity=self.thresholds['new_ip']['severity'],
                    description=f"Login from new IP address: {source_ip}",
                    event=event,
                    baseline=baseline,
                    details={
                        'new_ip': source_ip,
                        'known_ips': list(baseline.get('ips', {}).keys())
                    }
                )
                anomalies.append(anomaly)

        # Detection 2: Rare IP address
        elif self.thresholds['rare_ip']['enabled']:
            if source_ip and source_ip in baseline.get('ips', {}):
                ip_percentage = baseline['ips'][source_ip]['percentage']
                threshold = self.thresholds['rare_ip']['min_occurrence_threshold'] * 100

                if ip_percentage < threshold:
                    anomaly = self._create_anomaly(
                        username=username,
                        anomaly_type='rare_ip',
                        severity=self.thresholds['rare_ip']['severity'],
                        description=f"Login from rarely used IP: {source_ip} ({ip_percentage:.2f}% of logins)",
                        event=event,
                        baseline=baseline,
                        details={
                            'ip': source_ip,
                            'usage_percentage': ip_percentage,
                            'threshold': threshold
                        }
                    )
                    anomalies.append(anomaly)

        # Detection 3: New user agent
        if self.thresholds['new_user_agent']['enabled']:
            if user_agent and user_agent not in baseline.get('user_agents', {}):
                anomaly = self._create_anomaly(
                    username=username,
                    anomaly_type='new_user_agent',
                    severity=self.thresholds['new_user_agent']['severity'],
                    description=f"Login with new user agent",
                    event=event,
                    baseline=baseline,
                    details={
                        'new_user_agent': user_agent,
                        'known_user_agents': list(baseline.get('user_agents', {}).keys())
                    }
                )
                anomalies.append(anomaly)

        # Detection 4: New country
        if self.thresholds['new_country']['enabled'] and country:
            if country not in baseline.get('countries', {}):
                anomaly = self._create_anomaly(
                    username=username,
                    anomaly_type='new_country',
                    severity=self.thresholds['new_country']['severity'],
                    description=f"Login from new country: {country}",
                    event=event,
                    baseline=baseline,
                    details={
                        'new_country': country,
                        'known_countries': list(baseline.get('countries', {}).keys())
                    }
                )
                anomalies.append(anomaly)

        return anomalies

    def _detect_temporal_anomalies(self,
                                  events: List[Dict[str, Any]],
                                  baseline: Dict[str, Any],
                                  username: str) -> List[Dict[str, Any]]:
        """
        Detect temporal anomalies (e.g., multiple IPs in short time)

        Args:
            events: List of recent events
            baseline: User's baseline
            username: User identifier

        Returns:
            List of temporal anomalies
        """
        anomalies = []

        if not self.thresholds['multiple_ips_short_window']['enabled']:
            return anomalies

        time_window_minutes = self.thresholds['multiple_ips_short_window']['time_window_minutes']
        min_ip_count = self.thresholds['multiple_ips_short_window']['min_ip_count']

        # Group events by time windows
        ip_field_name = self.config['indices']['login_events']['fields']['source_ip']['name']
        timestamp_field_name = self.config['indices']['login_events']['fields']['timestamp']['name']

        # Sort events by timestamp
        sorted_events = sorted(
            events,
            key=lambda e: self._get_field_value(e, timestamp_field_name)
        )

        # Sliding window check
        for i, event in enumerate(sorted_events):
            event_time = datetime.fromisoformat(
                self._get_field_value(event, timestamp_field_name).replace('Z', '+00:00')
            )

            # Collect IPs in time window
            ips_in_window = set()
            window_end = event_time + timedelta(minutes=time_window_minutes)

            for j in range(i, len(sorted_events)):
                other_event = sorted_events[j]
                other_time = datetime.fromisoformat(
                    self._get_field_value(other_event, timestamp_field_name).replace('Z', '+00:00')
                )

                if other_time > window_end:
                    break

                ip = self._get_field_value(other_event, ip_field_name)
                if ip:
                    ips_in_window.add(ip)

            # Check if threshold exceeded
            if len(ips_in_window) >= min_ip_count:
                anomaly = self._create_anomaly(
                    username=username,
                    anomaly_type='multiple_ips_short_window',
                    severity=self.thresholds['multiple_ips_short_window']['severity'],
                    description=f"{len(ips_in_window)} different IPs used within {time_window_minutes} minutes",
                    event=event,
                    baseline=baseline,
                    details={
                        'ips': list(ips_in_window),
                        'ip_count': len(ips_in_window),
                        'time_window_minutes': time_window_minutes,
                        'start_time': event_time.isoformat(),
                        'end_time': window_end.isoformat()
                    }
                )

                # Only add if not already detected
                if not any(a['anomaly_type'] == 'multiple_ips_short_window' and
                          a['details']['start_time'] == anomaly['details']['start_time']
                          for a in anomalies):
                    anomalies.append(anomaly)

        return anomalies

    def _create_anomaly(self,
                       username: str,
                       anomaly_type: str,
                       severity: str,
                       description: str,
                       event: Dict[str, Any],
                       baseline: Dict[str, Any],
                       details: Dict[str, Any]) -> Dict[str, Any]:
        """
        Create anomaly record

        Args:
            username: User identifier
            anomaly_type: Type of anomaly
            severity: Severity level
            description: Description
            event: Triggering event
            baseline: User baseline
            details: Additional details

        Returns:
            Anomaly dictionary
        """
        timestamp_field = self.config['indices']['login_events']['fields']['timestamp']['name']

        anomaly = {
            'timestamp': datetime.utcnow().isoformat(),
            'event_timestamp': self._get_field_value(event, timestamp_field),
            'username': username,
            'anomaly_type': anomaly_type,
            'severity': severity,
            'description': description,
            'details': details
        }

        # Include full event details if configured
        if self.config['alerting'].get('include_event_details', True):
            anomaly['event_details'] = event

        # Include baseline context if configured
        if self.config['alerting'].get('include_context', True):
            anomaly['baseline_context'] = {
                'total_events': baseline.get('total_events'),
                'first_seen': baseline.get('first_seen'),
                'last_seen': baseline.get('last_seen'),
                'known_ips_count': len(baseline.get('ips', {})),
                'known_user_agents_count': len(baseline.get('user_agents', {})),
                'known_countries_count': len(baseline.get('countries', {}))
            }

        return anomaly

    def _get_field_value(self, doc: Dict[str, Any], field_path: str) -> Any:
        """
        Get nested field value from document

        Args:
            doc: Document dictionary
            field_path: Dot-separated field path (e.g., "user.name")

        Returns:
            Field value or None
        """
        parts = field_path.split('.')
        value = doc

        for part in parts:
            if isinstance(value, dict):
                value = value.get(part)
            else:
                return None

            if value is None:
                return None

        return value

    def _is_whitelisted_user(self, username: str) -> bool:
        """Check if user is whitelisted"""
        whitelist = self.config['detection']['whitelist'].get('users', [])
        return username in whitelist

    def _is_whitelisted_ip(self, ip: str) -> bool:
        """Check if IP is whitelisted"""
        whitelist = self.config['detection']['whitelist'].get('ips', [])
        return ip in whitelist

    def _is_whitelisted_user_agent(self, user_agent: str) -> bool:
        """Check if user agent is whitelisted"""
        whitelist = self.config['detection']['whitelist'].get('user_agents', [])
        return user_agent in whitelist
