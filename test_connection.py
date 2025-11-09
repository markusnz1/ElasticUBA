#!/usr/bin/env python3
"""
Connection Test and Configuration Validator
Tests Elasticsearch connection and validates field mappings
"""

import sys
import yaml
import argparse
from elasticsearch import Elasticsearch
from datetime import datetime, timedelta


class ConfigValidator:
    """Validates ElasticUBA configuration"""

    def __init__(self, config_path: str = 'config.yaml'):
        """Load configuration"""
        try:
            with open(config_path, 'r') as f:
                self.config = yaml.safe_load(f)
            print(f"✓ Configuration loaded from {config_path}")
        except Exception as e:
            print(f"✗ Failed to load configuration: {e}")
            sys.exit(1)

    def test_connection(self) -> bool:
        """Test Elasticsearch connection"""
        print("\n--- Testing Elasticsearch Connection ---")

        es_config = self.config['elasticsearch']

        # Build connection parameters
        conn_params = {
            'hosts': es_config['hosts'],
            'timeout': es_config.get('timeout', 30),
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

        try:
            es = Elasticsearch(**conn_params)
            info = es.info()

            print(f"✓ Connected to Elasticsearch")
            print(f"  Cluster: {info['cluster_name']}")
            print(f"  Version: {info['version']['number']}")
            print(f"  Build: {info['version']['build_flavor']}")

            # Check cluster health
            health = es.cluster.health()
            print(f"  Health: {health['status']}")
            print(f"  Nodes: {health['number_of_nodes']}")

            es.close()
            return True

        except Exception as e:
            print(f"✗ Connection failed: {e}")
            return False

    def test_index_access(self) -> bool:
        """Test access to login events index"""
        print("\n--- Testing Index Access ---")

        es_config = self.config['elasticsearch']
        index_name = self.config['indices']['login_events']['name']

        # Build connection
        conn_params = {
            'hosts': es_config['hosts'],
            'timeout': es_config.get('timeout', 30),
        }

        if 'api_key' in es_config and es_config['api_key']:
            conn_params['api_key'] = es_config['api_key']
        elif 'username' in es_config and 'password' in es_config:
            conn_params['basic_auth'] = (es_config['username'], es_config['password'])

        if es_config.get('verify_certs', True):
            conn_params['verify_certs'] = True
            if 'ca_certs' in es_config:
                conn_params['ca_certs'] = es_config['ca_certs']
        else:
            conn_params['verify_certs'] = False

        try:
            es = Elasticsearch(**conn_params)

            # Check if index exists
            if es.indices.exists(index=index_name):
                print(f"✓ Index '{index_name}' exists")

                # Get document count
                count_result = es.count(index=index_name)
                total_docs = count_result['count']
                print(f"  Total documents: {total_docs:,}")

                # Get recent document count
                time_from = datetime.utcnow() - timedelta(hours=24)
                recent_count = es.count(
                    index=index_name,
                    body={
                        "query": {
                            "range": {
                                self.config['indices']['login_events']['fields']['timestamp']['name']: {
                                    "gte": time_from.isoformat()
                                }
                            }
                        }
                    }
                )['count']
                print(f"  Documents (last 24h): {recent_count:,}")

                es.close()
                return True

            else:
                print(f"✗ Index '{index_name}' does not exist")
                print(f"  Available indices:")
                indices = es.cat.indices(format='json')
                for idx in indices[:10]:
                    print(f"    - {idx['index']}")
                es.close()
                return False

        except Exception as e:
            print(f"✗ Index access failed: {e}")
            return False

    def validate_field_mappings(self) -> bool:
        """Validate field mappings against actual index"""
        print("\n--- Validating Field Mappings ---")

        es_config = self.config['elasticsearch']
        index_name = self.config['indices']['login_events']['name']
        fields = self.config['indices']['login_events']['fields']

        # Build connection
        conn_params = {
            'hosts': es_config['hosts'],
            'timeout': es_config.get('timeout', 30),
        }

        if 'api_key' in es_config and es_config['api_key']:
            conn_params['api_key'] = es_config['api_key']
        elif 'username' in es_config and 'password' in es_config:
            conn_params['basic_auth'] = (es_config['username'], es_config['password'])

        if es_config.get('verify_certs', True):
            conn_params['verify_certs'] = True
            if 'ca_certs' in es_config:
                conn_params['ca_certs'] = es_config['ca_certs']
        else:
            conn_params['verify_certs'] = False

        try:
            es = Elasticsearch(**conn_params)

            # Get a sample document
            sample_query = {
                "size": 1,
                "query": {"match_all": {}},
                "sort": [{fields['timestamp']['name']: {"order": "desc"}}]
            }

            result = es.search(index=index_name, body=sample_query)

            if result['hits']['total']['value'] == 0:
                print("✗ No documents found in index")
                es.close()
                return False

            sample_doc = result['hits']['hits'][0]['_source']

            # Validate each field
            all_valid = True
            for field_key, field_config in fields.items():
                if not field_config.get('enabled', True) and field_key in ['geo_country', 'result', 'application']:
                    continue

                field_name = field_config['name']
                field_value = self._get_nested_value(sample_doc, field_name)

                if field_value is not None:
                    print(f"✓ Field '{field_key}' ({field_name}): Found")
                    print(f"    Sample value: {str(field_value)[:100]}")
                else:
                    print(f"✗ Field '{field_key}' ({field_name}): NOT FOUND")
                    print(f"    Check your field mapping configuration")
                    all_valid = False

            if all_valid:
                print(f"\n✓ All required fields validated successfully")
            else:
                print(f"\n✗ Some fields are missing - please update your configuration")
                print(f"\nSample document structure:")
                self._print_document_structure(sample_doc, indent=2)

            es.close()
            return all_valid

        except Exception as e:
            print(f"✗ Field validation failed: {e}")
            return False

    def _get_nested_value(self, doc: dict, field_path: str):
        """Get nested field value from document"""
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

    def _print_document_structure(self, doc: dict, indent: int = 0, max_depth: int = 3):
        """Print document structure"""
        if indent > max_depth * 2:
            return

        for key, value in doc.items():
            if isinstance(value, dict):
                print(f"{' ' * indent}{key}:")
                self._print_document_structure(value, indent + 2, max_depth)
            elif isinstance(value, list):
                print(f"{' ' * indent}{key}: [array with {len(value)} items]")
            else:
                print(f"{' ' * indent}{key}: {type(value).__name__}")

    def run_all_tests(self) -> bool:
        """Run all validation tests"""
        print("=" * 60)
        print("ElasticUBA Configuration Validator")
        print("=" * 60)

        tests = [
            ("Connection", self.test_connection),
            ("Index Access", self.test_index_access),
            ("Field Mappings", self.validate_field_mappings),
        ]

        results = []
        for test_name, test_func in tests:
            try:
                result = test_func()
                results.append((test_name, result))
            except Exception as e:
                print(f"\n✗ {test_name} test failed with error: {e}")
                results.append((test_name, False))

        # Summary
        print("\n" + "=" * 60)
        print("Test Summary")
        print("=" * 60)

        all_passed = True
        for test_name, result in results:
            status = "✓ PASS" if result else "✗ FAIL"
            print(f"{status}: {test_name}")
            if not result:
                all_passed = False

        print("=" * 60)

        if all_passed:
            print("\n✓ All tests passed! Your configuration is ready.")
            return True
        else:
            print("\n✗ Some tests failed. Please review the errors above.")
            return False


def main():
    parser = argparse.ArgumentParser(
        description='Test ElasticUBA configuration and connection'
    )

    parser.add_argument(
        '--config',
        default='config.yaml',
        help='Path to configuration file (default: config.yaml)'
    )

    args = parser.parse_args()

    validator = ConfigValidator(config_path=args.config)
    success = validator.run_all_tests()

    sys.exit(0 if success else 1)


if __name__ == '__main__':
    main()
