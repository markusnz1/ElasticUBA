"""
Elasticsearch Client for Efficient UBA Queries
Optimized for handling 100k+ users with large datasets
"""

import logging
from typing import Dict, List, Any, Optional, Generator
from datetime import datetime, timedelta
from elasticsearch import Elasticsearch, helpers
from elasticsearch.exceptions import ConnectionError, TransportError


class ElasticsearchUBAClient:
    """Efficient Elasticsearch client for UBA operations"""

    def __init__(self, config: Dict[str, Any]):
        """
        Initialize Elasticsearch client with configuration

        Args:
            config: Configuration dictionary from YAML
        """
        self.config = config
        self.logger = logging.getLogger(__name__)

        # Extract ES config
        es_config = config['elasticsearch']

        # Build connection parameters
        conn_params = {
            'hosts': es_config['hosts'],
            'timeout': es_config.get('timeout', 30),
            'max_retries': es_config.get('max_retries', 3),
            'retry_on_timeout': True,
        }

        # Authentication
        if 'api_key' in es_config and es_config['api_key']:
            conn_params['api_key'] = es_config['api_key']
        elif 'username' in es_config and 'password' in es_config:
            conn_params['basic_auth'] = (es_config['username'], es_config['password'])

        # SSL/TLS
        if es_config.get('verify_certs', True):
            conn_params['verify_certs'] = True
            if 'ca_certs' in es_config:
                conn_params['ca_certs'] = es_config['ca_certs']
        else:
            conn_params['verify_certs'] = False

        # Initialize client
        self.client = Elasticsearch(**conn_params)

        # Test connection
        try:
            info = self.client.info()
            self.logger.info(f"Connected to Elasticsearch {info['version']['number']}")
        except Exception as e:
            self.logger.error(f"Failed to connect to Elasticsearch: {e}")
            raise

        # Cache field mappings for easy access
        self.fields = config['indices']['login_events']['fields']
        self.index_name = config['indices']['login_events']['name']

    def get_all_users(self,
                      time_from: Optional[datetime] = None,
                      time_to: Optional[datetime] = None,
                      batch_size: int = 1000) -> Generator[List[str], None, None]:
        """
        Efficiently retrieve all unique users using composite aggregation
        This handles 100k+ users without memory issues

        Args:
            time_from: Start time for filtering
            time_to: End time for filtering
            batch_size: Number of users per batch

        Yields:
            Lists of user identifiers
        """
        user_field = self.fields['user']['name']
        timestamp_field = self.fields['timestamp']['name']

        # Build time range filter
        query = {"match_all": {}}
        if time_from or time_to:
            query = {
                "range": {
                    timestamp_field: {}
                }
            }
            if time_from:
                query["range"][timestamp_field]["gte"] = time_from.isoformat()
            if time_to:
                query["range"][timestamp_field]["lte"] = time_to.isoformat()

        # Use composite aggregation for efficient pagination
        agg_body = {
            "size": 0,
            "query": query,
            "aggs": {
                "users": {
                    "composite": {
                        "size": batch_size,
                        "sources": [
                            {"user": {"terms": {"field": user_field}}}
                        ]
                    }
                }
            }
        }

        after_key = None
        total_users = 0

        while True:
            if after_key:
                agg_body["aggs"]["users"]["composite"]["after"] = after_key

            try:
                response = self.client.search(
                    index=self.index_name,
                    body=agg_body,
                    request_timeout=60
                )

                buckets = response['aggregations']['users']['buckets']
                if not buckets:
                    break

                # Extract user identifiers
                users = [bucket['key']['user'] for bucket in buckets]
                total_users += len(users)

                self.logger.debug(f"Retrieved batch of {len(users)} users (total: {total_users})")
                yield users

                # Check if there are more results
                if 'after_key' in response['aggregations']['users']:
                    after_key = response['aggregations']['users']['after_key']
                else:
                    break

            except Exception as e:
                self.logger.error(f"Error fetching users: {e}")
                raise

        self.logger.info(f"Retrieved total of {total_users} unique users")

    def get_user_baseline_data(self,
                               username: str,
                               lookback_days: int = 30,
                               min_events: int = 10) -> Optional[Dict[str, Any]]:
        """
        Get baseline data for a specific user

        Args:
            username: User identifier
            lookback_days: How many days to look back
            min_events: Minimum events required

        Returns:
            Dictionary with user's baseline data or None
        """
        user_field = self.fields['user']['name']
        timestamp_field = self.fields['timestamp']['name']
        ip_field = self.fields['source_ip']['name']
        ua_field = self.fields['user_agent']['name']

        # Time range
        time_from = datetime.utcnow() - timedelta(days=lookback_days)

        # Build query for successful logins only
        must_clauses = [
            {"term": {user_field: username}},
            {"range": {timestamp_field: {"gte": time_from.isoformat()}}}
        ]

        # Add success filter if configured
        if self.config['detection'].get('successful_logins_only', True):
            result_field = self.fields.get('result', {})
            if result_field.get('enabled'):
                success_values = result_field.get('success_values', ['success'])
                must_clauses.append({
                    "terms": {result_field['name']: success_values}
                })

        query = {
            "size": 0,
            "query": {
                "bool": {
                    "must": must_clauses
                }
            },
            "aggs": {
                "total_events": {
                    "value_count": {"field": timestamp_field}
                },
                "unique_ips": {
                    "terms": {
                        "field": ip_field,
                        "size": self.config['baseline']['max_unique_ips']
                    }
                },
                "unique_user_agents": {
                    "terms": {
                        "field": ua_field,
                        "size": self.config['baseline']['max_unique_user_agents']
                    }
                },
                "first_seen": {
                    "min": {"field": timestamp_field}
                },
                "last_seen": {
                    "max": {"field": timestamp_field}
                }
            }
        }

        # Add geo country aggregation if enabled
        geo_field = self.fields.get('geo_country', {})
        if geo_field.get('enabled'):
            query['aggs']['unique_countries'] = {
                "terms": {
                    "field": geo_field['name'],
                    "size": 100
                }
            }

        try:
            response = self.client.search(
                index=self.index_name,
                body=query
            )

            total_events = response['aggregations']['total_events']['value']

            # Check if user has enough events
            if total_events < min_events:
                self.logger.debug(f"User {username} has only {total_events} events (min: {min_events})")
                return None

            # Extract baseline data
            baseline = {
                'username': username,
                'total_events': total_events,
                'first_seen': response['aggregations']['first_seen']['value_as_string'],
                'last_seen': response['aggregations']['last_seen']['value_as_string'],
                'ips': {},
                'user_agents': {},
                'created_at': datetime.utcnow().isoformat()
            }

            # Process IP addresses with counts
            for bucket in response['aggregations']['unique_ips']['buckets']:
                ip = bucket['key']
                count = bucket['doc_count']
                baseline['ips'][ip] = {
                    'count': count,
                    'percentage': (count / total_events) * 100
                }

            # Process user agents with counts
            for bucket in response['aggregations']['unique_user_agents']['buckets']:
                ua = bucket['key']
                count = bucket['doc_count']
                baseline['user_agents'][ua] = {
                    'count': count,
                    'percentage': (count / total_events) * 100
                }

            # Process countries if available
            if 'unique_countries' in response['aggregations']:
                baseline['countries'] = {}
                for bucket in response['aggregations']['unique_countries']['buckets']:
                    country = bucket['key']
                    count = bucket['doc_count']
                    baseline['countries'][country] = {
                        'count': count,
                        'percentage': (count / total_events) * 100
                    }

            return baseline

        except Exception as e:
            self.logger.error(f"Error getting baseline for user {username}: {e}")
            return None

    def get_recent_events(self,
                          username: str,
                          hours: int = 1) -> List[Dict[str, Any]]:
        """
        Get recent login events for a user

        Args:
            username: User identifier
            hours: How many hours to look back

        Returns:
            List of login events
        """
        user_field = self.fields['user']['name']
        timestamp_field = self.fields['timestamp']['name']

        time_from = datetime.utcnow() - timedelta(hours=hours)

        # Build query
        must_clauses = [
            {"term": {user_field: username}},
            {"range": {timestamp_field: {"gte": time_from.isoformat()}}}
        ]

        # Add success filter if configured
        if self.config['detection'].get('successful_logins_only', True):
            result_field = self.fields.get('result', {})
            if result_field.get('enabled'):
                success_values = result_field.get('success_values', ['success'])
                must_clauses.append({
                    "terms": {result_field['name']: success_values}
                })

        query = {
            "size": 1000,
            "query": {
                "bool": {
                    "must": must_clauses
                }
            },
            "sort": [{timestamp_field: {"order": "desc"}}]
        }

        try:
            response = self.client.search(
                index=self.index_name,
                body=query
            )

            events = []
            for hit in response['hits']['hits']:
                events.append(hit['_source'])

            return events

        except Exception as e:
            self.logger.error(f"Error getting recent events for {username}: {e}")
            return []

    def store_baseline(self, baseline: Dict[str, Any]) -> bool:
        """
        Store user baseline in Elasticsearch

        Args:
            baseline: Baseline data dictionary

        Returns:
            True if successful
        """
        index_name = self.config['indices']['baselines']['name']

        try:
            # Ensure index exists
            self._ensure_baseline_index_exists()

            # Use username as document ID for easy updates
            doc_id = baseline['username']

            response = self.client.index(
                index=index_name,
                id=doc_id,
                document=baseline,
                refresh='wait_for'
            )

            return response['result'] in ['created', 'updated']

        except Exception as e:
            self.logger.error(f"Error storing baseline: {e}")
            return False

    def get_baseline(self, username: str) -> Optional[Dict[str, Any]]:
        """
        Retrieve stored baseline for a user

        Args:
            username: User identifier

        Returns:
            Baseline dictionary or None
        """
        index_name = self.config['indices']['baselines']['name']

        try:
            response = self.client.get(
                index=index_name,
                id=username,
                ignore=404
            )

            if response['found']:
                return response['_source']
            return None

        except Exception as e:
            self.logger.error(f"Error retrieving baseline for {username}: {e}")
            return None

    def store_alert(self, alert: Dict[str, Any]) -> bool:
        """
        Store detected anomaly alert

        Args:
            alert: Alert data dictionary

        Returns:
            True if successful
        """
        index_name = self.config['indices']['alerts']['name']

        try:
            # Ensure index exists
            self._ensure_alerts_index_exists()

            response = self.client.index(
                index=index_name,
                document=alert,
                refresh='wait_for'
            )

            return response['result'] == 'created'

        except Exception as e:
            self.logger.error(f"Error storing alert: {e}")
            return False

    def _ensure_baseline_index_exists(self):
        """Create baseline index if it doesn't exist"""
        index_name = self.config['indices']['baselines']['name']

        if not self.client.indices.exists(index=index_name):
            mappings = {
                "mappings": {
                    "properties": {
                        "username": {"type": "keyword"},
                        "total_events": {"type": "long"},
                        "first_seen": {"type": "date"},
                        "last_seen": {"type": "date"},
                        "created_at": {"type": "date"},
                        "ips": {"type": "object", "enabled": False},
                        "user_agents": {"type": "object", "enabled": False},
                        "countries": {"type": "object", "enabled": False}
                    }
                }
            }

            self.client.indices.create(index=index_name, body=mappings)
            self.logger.info(f"Created baseline index: {index_name}")

    def _ensure_alerts_index_exists(self):
        """Create alerts index if it doesn't exist"""
        index_name = self.config['indices']['alerts']['name']

        if not self.client.indices.exists(index=index_name):
            mappings = {
                "mappings": {
                    "properties": {
                        "timestamp": {"type": "date"},
                        "username": {"type": "keyword"},
                        "anomaly_type": {"type": "keyword"},
                        "severity": {"type": "keyword"},
                        "description": {"type": "text"},
                        "event_details": {"type": "object", "enabled": False},
                        "baseline_context": {"type": "object", "enabled": False}
                    }
                }
            }

            self.client.indices.create(index=index_name, body=mappings)
            self.logger.info(f"Created alerts index: {index_name}")

    def close(self):
        """Close Elasticsearch connection"""
        try:
            self.client.close()
            self.logger.info("Elasticsearch connection closed")
        except Exception as e:
            self.logger.error(f"Error closing connection: {e}")
