"""
Baseline Builder for UBA
Efficiently builds user behavior baselines from historical data
"""

import logging
from typing import Dict, Any, Optional
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
from elasticsearch_client import ElasticsearchUBAClient


class BaselineBuilder:
    """Builds and manages user behavior baselines"""

    def __init__(self, es_client: ElasticsearchUBAClient, config: Dict[str, Any]):
        """
        Initialize baseline builder

        Args:
            es_client: Elasticsearch client instance
            config: Configuration dictionary
        """
        self.es_client = es_client
        self.config = config
        self.logger = logging.getLogger(__name__)

        # Cache for baselines if enabled
        self.cache = {} if config['performance'].get('cache_baselines', True) else None
        self.cache_ttl = config['performance'].get('cache_ttl', 3600)

    def build_all_baselines(self, force_rebuild: bool = False) -> Dict[str, Any]:
        """
        Build baselines for all users in the system
        Uses concurrent processing for efficiency

        Args:
            force_rebuild: Force rebuild even if recent baseline exists

        Returns:
            Dictionary with build statistics
        """
        self.logger.info("Starting baseline building for all users...")

        stats = {
            'total_users': 0,
            'baselines_created': 0,
            'baselines_skipped': 0,
            'baselines_failed': 0,
            'insufficient_data': 0,
            'start_time': datetime.utcnow().isoformat()
        }

        # Get baseline config
        lookback_days = self.config['baseline']['learning_period_days']
        min_events = self.config['baseline']['min_events']
        batch_size = self.config['performance']['user_batch_size']
        max_workers = self.config['performance']['concurrent_requests']

        # Calculate time range for user discovery
        time_from = datetime.utcnow() - timedelta(days=lookback_days)

        try:
            # Process users in batches
            for user_batch in self.es_client.get_all_users(
                time_from=time_from,
                batch_size=batch_size
            ):
                stats['total_users'] += len(user_batch)

                # Process batch concurrently
                with ThreadPoolExecutor(max_workers=max_workers) as executor:
                    futures = {
                        executor.submit(
                            self._build_user_baseline,
                            username,
                            lookback_days,
                            min_events,
                            force_rebuild
                        ): username
                        for username in user_batch
                    }

                    for future in as_completed(futures):
                        username = futures[future]
                        try:
                            result = future.result()

                            if result == 'created':
                                stats['baselines_created'] += 1
                            elif result == 'skipped':
                                stats['baselines_skipped'] += 1
                            elif result == 'insufficient_data':
                                stats['insufficient_data'] += 1
                            else:
                                stats['baselines_failed'] += 1

                        except Exception as e:
                            self.logger.error(f"Error building baseline for {username}: {e}")
                            stats['baselines_failed'] += 1

                # Log progress
                self.logger.info(
                    f"Progress: {stats['total_users']} users processed, "
                    f"{stats['baselines_created']} created, "
                    f"{stats['baselines_skipped']} skipped, "
                    f"{stats['insufficient_data']} insufficient data"
                )

        except Exception as e:
            self.logger.error(f"Error in baseline building process: {e}")
            stats['error'] = str(e)

        stats['end_time'] = datetime.utcnow().isoformat()
        self.logger.info(f"Baseline building completed. Stats: {stats}")

        return stats

    def _build_user_baseline(self,
                            username: str,
                            lookback_days: int,
                            min_events: int,
                            force_rebuild: bool = False) -> str:
        """
        Build baseline for a single user

        Args:
            username: User identifier
            lookback_days: Historical period in days
            min_events: Minimum events required
            force_rebuild: Force rebuild

        Returns:
            Status: 'created', 'skipped', 'insufficient_data', or 'failed'
        """
        try:
            # Check if baseline already exists and is recent
            if not force_rebuild:
                existing = self.es_client.get_baseline(username)
                if existing:
                    created_at = datetime.fromisoformat(existing['created_at'])
                    age_days = (datetime.utcnow() - created_at).days
                    rebuild_interval = self.config['baseline']['rebuild_interval_days']

                    if age_days < rebuild_interval:
                        self.logger.debug(
                            f"Baseline for {username} is recent ({age_days} days old), skipping"
                        )
                        return 'skipped'

            # Get baseline data from Elasticsearch
            baseline = self.es_client.get_user_baseline_data(
                username=username,
                lookback_days=lookback_days,
                min_events=min_events
            )

            if baseline is None:
                return 'insufficient_data'

            # Store baseline
            success = self.es_client.store_baseline(baseline)

            if success:
                # Update cache if enabled
                if self.cache is not None:
                    self.cache[username] = {
                        'baseline': baseline,
                        'cached_at': datetime.utcnow()
                    }

                self.logger.debug(f"Created baseline for {username}: {baseline['total_events']} events")
                return 'created'
            else:
                return 'failed'

        except Exception as e:
            self.logger.error(f"Error building baseline for {username}: {e}")
            return 'failed'

    def get_baseline(self, username: str, refresh: bool = False) -> Optional[Dict[str, Any]]:
        """
        Get baseline for a user (with caching support)

        Args:
            username: User identifier
            refresh: Force refresh from Elasticsearch

        Returns:
            Baseline dictionary or None
        """
        # Check cache first
        if self.cache is not None and not refresh:
            cached = self.cache.get(username)
            if cached:
                cached_at = cached['cached_at']
                age_seconds = (datetime.utcnow() - cached_at).total_seconds()

                if age_seconds < self.cache_ttl:
                    self.logger.debug(f"Returning cached baseline for {username}")
                    return cached['baseline']

        # Fetch from Elasticsearch
        baseline = self.es_client.get_baseline(username)

        # Update cache
        if baseline and self.cache is not None:
            self.cache[username] = {
                'baseline': baseline,
                'cached_at': datetime.utcnow()
            }

        return baseline

    def build_baseline_for_user(self, username: str, force: bool = True) -> Optional[Dict[str, Any]]:
        """
        Build baseline for a specific user

        Args:
            username: User identifier
            force: Force rebuild even if exists

        Returns:
            Baseline dictionary or None
        """
        lookback_days = self.config['baseline']['learning_period_days']
        min_events = self.config['baseline']['min_events']

        result = self._build_user_baseline(username, lookback_days, min_events, force)

        if result == 'created':
            return self.get_baseline(username, refresh=True)
        elif result == 'insufficient_data':
            self.logger.warning(f"User {username} has insufficient data for baseline")
        elif result == 'failed':
            self.logger.error(f"Failed to build baseline for {username}")

        return None

    def clear_cache(self):
        """Clear the baseline cache"""
        if self.cache is not None:
            self.cache.clear()
            self.logger.info("Baseline cache cleared")

    def get_baseline_stats(self) -> Dict[str, Any]:
        """
        Get statistics about stored baselines

        Returns:
            Dictionary with statistics
        """
        index_name = self.config['indices']['baselines']['name']

        try:
            # Check if index exists
            if not self.es_client.client.indices.exists(index=index_name):
                return {
                    'total_baselines': 0,
                    'index_exists': False
                }

            # Get count
            count_response = self.es_client.client.count(index=index_name)

            # Get index stats
            stats_response = self.es_client.client.indices.stats(index=index_name)

            stats = {
                'total_baselines': count_response['count'],
                'index_exists': True,
                'index_size_bytes': stats_response['_all']['total']['store']['size_in_bytes'],
                'cache_enabled': self.cache is not None,
                'cached_items': len(self.cache) if self.cache else 0
            }

            return stats

        except Exception as e:
            self.logger.error(f"Error getting baseline stats: {e}")
            return {'error': str(e)}
