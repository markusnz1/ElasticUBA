#!/usr/bin/env python3
"""
ElasticUBA Monitor
Main script for running User Behavior Analytics on Azure login activity
"""

import argparse
import json
import logging
import sys
import yaml
from datetime import datetime
from typing import Dict, Any, List
from concurrent.futures import ThreadPoolExecutor, as_completed

from elasticsearch_client import ElasticsearchUBAClient
from baseline_builder import BaselineBuilder
from anomaly_detector import AnomalyDetector


class UBAMonitor:
    """Main UBA monitoring orchestrator"""

    def __init__(self, config_path: str = 'config.yaml'):
        """
        Initialize UBA monitor

        Args:
            config_path: Path to configuration file
        """
        # Load configuration
        with open(config_path, 'r') as f:
            self.config = yaml.safe_load(f)

        # Setup logging
        self._setup_logging()

        self.logger = logging.getLogger(__name__)
        self.logger.info(f"Loaded configuration from {config_path}")

        # Initialize components
        self.es_client = ElasticsearchUBAClient(self.config)
        self.baseline_builder = BaselineBuilder(self.es_client, self.config)
        self.anomaly_detector = AnomalyDetector(
            self.es_client,
            self.baseline_builder,
            self.config
        )

        # Output handlers
        self.alert_outputs = self.config['alerting']['outputs']

    def _setup_logging(self):
        """Setup logging configuration"""
        log_config = self.config.get('logging', {})
        level = getattr(logging, log_config.get('level', 'INFO'))
        log_format = log_config.get('format', 'text')

        if log_format == 'json':
            formatter = logging.Formatter(
                '{"time": "%(asctime)s", "level": "%(levelname)s", '
                '"logger": "%(name)s", "message": "%(message)s"}'
            )
        else:
            formatter = logging.Formatter(
                '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
            )

        # Root logger
        root_logger = logging.getLogger()
        root_logger.setLevel(level)

        # Console handler
        if log_config.get('console', True):
            console_handler = logging.StreamHandler(sys.stdout)
            console_handler.setFormatter(formatter)
            root_logger.addHandler(console_handler)

        # File handler
        if 'file' in log_config:
            file_handler = logging.FileHandler(log_config['file'])
            file_handler.setFormatter(formatter)
            root_logger.addHandler(file_handler)

    def build_baselines(self, force: bool = False) -> Dict[str, Any]:
        """
        Build baselines for all users

        Args:
            force: Force rebuild of all baselines

        Returns:
            Statistics dictionary
        """
        self.logger.info("Starting baseline building process...")
        stats = self.baseline_builder.build_all_baselines(force_rebuild=force)
        self.logger.info(f"Baseline building completed: {stats}")
        return stats

    def build_baseline_for_user(self, username: str) -> bool:
        """
        Build baseline for a specific user

        Args:
            username: User identifier

        Returns:
            True if successful
        """
        self.logger.info(f"Building baseline for user: {username}")
        baseline = self.baseline_builder.build_baseline_for_user(username, force=True)

        if baseline:
            self.logger.info(
                f"Baseline created for {username}: "
                f"{baseline['total_events']} events, "
                f"{len(baseline['ips'])} unique IPs, "
                f"{len(baseline['user_agents'])} unique user agents"
            )
            return True
        else:
            self.logger.error(f"Failed to create baseline for {username}")
            return False

    def detect_anomalies(self, username: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Detect anomalies for all users or specific user

        Args:
            username: Optional specific user to analyze

        Returns:
            List of all detected anomalies
        """
        all_anomalies = []

        if username:
            # Analyze specific user
            self.logger.info(f"Analyzing user: {username}")
            anomalies = self.anomaly_detector.detect_anomalies_for_user(username)
            all_anomalies.extend(anomalies)

            self.logger.info(f"Found {len(anomalies)} anomalies for {username}")

        else:
            # Analyze all users with recent activity
            self.logger.info("Analyzing all users for anomalies...")

            analysis_window = self.config['detection']['analysis_window_hours']
            time_from = datetime.utcnow() - timedelta(hours=analysis_window)

            batch_size = self.config['performance']['user_batch_size']
            max_workers = self.config['performance']['concurrent_requests']

            user_count = 0
            anomaly_count = 0

            for user_batch in self.es_client.get_all_users(
                time_from=time_from,
                batch_size=batch_size
            ):
                user_count += len(user_batch)

                # Process batch concurrently
                with ThreadPoolExecutor(max_workers=max_workers) as executor:
                    futures = {
                        executor.submit(
                            self.anomaly_detector.detect_anomalies_for_user,
                            user
                        ): user
                        for user in user_batch
                    }

                    for future in as_completed(futures):
                        user = futures[future]
                        try:
                            anomalies = future.result()
                            all_anomalies.extend(anomalies)
                            anomaly_count += len(anomalies)

                            if anomalies:
                                self.logger.info(
                                    f"Found {len(anomalies)} anomalies for {user}"
                                )

                        except Exception as e:
                            self.logger.error(f"Error analyzing {user}: {e}")

                # Log progress
                self.logger.info(
                    f"Progress: {user_count} users analyzed, "
                    f"{anomaly_count} anomalies detected"
                )

        # Handle detected anomalies
        for anomaly in all_anomalies:
            self._handle_anomaly(anomaly)

        self.logger.info(f"Total anomalies detected: {len(all_anomalies)}")
        return all_anomalies

    def _handle_anomaly(self, anomaly: Dict[str, Any]):
        """
        Handle detected anomaly (store, log, alert)

        Args:
            anomaly: Anomaly dictionary
        """
        # Output to Elasticsearch
        if self.alert_outputs['elasticsearch']['enabled']:
            try:
                self.es_client.store_alert(anomaly)
            except Exception as e:
                self.logger.error(f"Failed to store alert in Elasticsearch: {e}")

        # Output to file
        if self.alert_outputs['file']['enabled']:
            try:
                file_path = self.alert_outputs['file']['path']
                with open(file_path, 'a') as f:
                    f.write(json.dumps(anomaly) + '\n')
            except Exception as e:
                self.logger.error(f"Failed to write alert to file: {e}")

        # Output to console
        if self.alert_outputs['console']['enabled']:
            if self.alert_outputs['console'].get('verbose', True):
                print(json.dumps(anomaly, indent=2))
            else:
                print(
                    f"[{anomaly['severity'].upper()}] {anomaly['username']}: "
                    f"{anomaly['description']}"
                )

    def get_baseline_stats(self) -> Dict[str, Any]:
        """Get baseline statistics"""
        return self.baseline_builder.get_baseline_stats()

    def show_user_baseline(self, username: str):
        """
        Display baseline for a specific user

        Args:
            username: User identifier
        """
        baseline = self.baseline_builder.get_baseline(username)

        if baseline:
            print(f"\nBaseline for user: {username}")
            print("=" * 60)
            print(f"Total events: {baseline['total_events']}")
            print(f"First seen: {baseline['first_seen']}")
            print(f"Last seen: {baseline['last_seen']}")
            print(f"Baseline created: {baseline['created_at']}")

            print(f"\nKnown IP addresses ({len(baseline['ips'])}):")
            for ip, data in sorted(
                baseline['ips'].items(),
                key=lambda x: x[1]['count'],
                reverse=True
            )[:10]:
                print(f"  {ip}: {data['count']} logins ({data['percentage']:.1f}%)")

            if len(baseline['ips']) > 10:
                print(f"  ... and {len(baseline['ips']) - 10} more")

            print(f"\nKnown user agents ({len(baseline['user_agents'])}):")
            for ua, data in sorted(
                baseline['user_agents'].items(),
                key=lambda x: x[1]['count'],
                reverse=True
            )[:5]:
                print(f"  {data['count']} logins ({data['percentage']:.1f}%): {ua[:80]}")

            if len(baseline['user_agents']) > 5:
                print(f"  ... and {len(baseline['user_agents']) - 5} more")

            if 'countries' in baseline:
                print(f"\nKnown countries ({len(baseline['countries'])}):")
                for country, data in sorted(
                    baseline['countries'].items(),
                    key=lambda x: x[1]['count'],
                    reverse=True
                ):
                    print(f"  {country}: {data['count']} logins ({data['percentage']:.1f}%)")

        else:
            print(f"No baseline found for user: {username}")

    def close(self):
        """Close connections"""
        self.es_client.close()


def main():
    """Main entry point"""
    parser = argparse.ArgumentParser(
        description='ElasticUBA - User Behavior Analytics for Azure login activity',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Build baselines for all users
  python uba_monitor.py build-baselines

  # Force rebuild all baselines
  python uba_monitor.py build-baselines --force

  # Build baseline for specific user
  python uba_monitor.py build-baseline --user john@example.com

  # Detect anomalies for all users
  python uba_monitor.py detect

  # Detect anomalies for specific user
  python uba_monitor.py detect --user john@example.com

  # Show baseline for user
  python uba_monitor.py show-baseline --user john@example.com

  # Show baseline statistics
  python uba_monitor.py stats
        """
    )

    parser.add_argument(
        'command',
        choices=['build-baselines', 'build-baseline', 'detect', 'show-baseline', 'stats'],
        help='Command to execute'
    )

    parser.add_argument(
        '--config',
        default='config.yaml',
        help='Path to configuration file (default: config.yaml)'
    )

    parser.add_argument(
        '--user',
        help='Specific user to analyze'
    )

    parser.add_argument(
        '--force',
        action='store_true',
        help='Force rebuild of baselines'
    )

    args = parser.parse_args()

    # Initialize monitor
    try:
        monitor = UBAMonitor(config_path=args.config)
    except Exception as e:
        print(f"Error initializing UBA monitor: {e}", file=sys.stderr)
        sys.exit(1)

    try:
        # Execute command
        if args.command == 'build-baselines':
            stats = monitor.build_baselines(force=args.force)
            print("\nBaseline Building Statistics:")
            print(json.dumps(stats, indent=2))

        elif args.command == 'build-baseline':
            if not args.user:
                print("Error: --user required for build-baseline command", file=sys.stderr)
                sys.exit(1)
            success = monitor.build_baseline_for_user(args.user)
            sys.exit(0 if success else 1)

        elif args.command == 'detect':
            anomalies = monitor.detect_anomalies(username=args.user)
            print(f"\nDetected {len(anomalies)} anomalies")

        elif args.command == 'show-baseline':
            if not args.user:
                print("Error: --user required for show-baseline command", file=sys.stderr)
                sys.exit(1)
            monitor.show_user_baseline(args.user)

        elif args.command == 'stats':
            stats = monitor.get_baseline_stats()
            print("\nBaseline Statistics:")
            print(json.dumps(stats, indent=2))

    except KeyboardInterrupt:
        print("\nInterrupted by user")
        sys.exit(1)

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)

    finally:
        monitor.close()


if __name__ == '__main__':
    # Import timedelta here for the detect function
    from datetime import timedelta
    main()
