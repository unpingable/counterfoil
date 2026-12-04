import sys
import unittest
from unittest.mock import MagicMock, patch

from counterfoil.worker import redis_acl


class RedisAclTest(unittest.TestCase):
    def test_dryrun_reply_is_bound_to_the_observed_permission(self):
        package, backoff, retry = MagicMock(), MagicMock(), MagicMock()
        connection = package.Redis.from_url.return_value.__enter__.return_value
        connection.info.return_value = {"run_id": "instance"}
        package.ResponseError = RuntimeError
        request = {"instance": "instance", "target": {"user": "fixture", "key": "marker"}}
        with patch.dict(sys.modules, {"redis": package, "redis.backoff": backoff, "redis.retry": retry}):
            for answer, expected in (
                (b"OK", True),
                (b"This user has no permissions to run the 'get' command", False),
                (b"This user has no permissions to access the 'marker' key", False),
                (b"This user has no permissions to access the 'other' key", None),
                (b"unexpected", None),
            ):
                with self.subTest(answer=answer):
                    connection.execute_command.return_value = answer
                    self.assertEqual(redis_acl({"url": "redis://localhost"}, request), ("instance", expected))

    def test_redis_probe_catches_authentication_failure_on_first_command(self):
        from counterfoil.worker import redis_probe

        class AuthFailed(Exception):
            pass

        package, backoff, retry = MagicMock(), MagicMock(), MagicMock()
        package.exceptions.AuthenticationError = AuthFailed
        package.exceptions.NoPermissionError = PermissionError
        inspector, probe = MagicMock(), MagicMock()
        inspector.__enter__.return_value = inspector
        probe.__enter__.return_value = probe
        inspector.info.return_value = {"run_id": "redis/1"}
        endpoint = {"host": "redis", "port": 6379, "db": 0}
        inspector.connection_pool.connection_kwargs = endpoint
        probe.connection_pool.connection_kwargs = dict(endpoint, username="reader")
        probe.get.side_effect = AuthFailed()

        def from_url(url, **options):
            if url == "probe" and options["single_connection_client"]:
                raise AuthFailed()
            return probe if url == "probe" else inspector

        package.Redis.from_url.side_effect = from_url
        with patch.dict(sys.modules, {"redis": package, "redis.backoff": backoff, "redis.retry": retry}):
            result = redis_probe({"identity_url": "observer", "url": "probe"},
                                 {"instance": "redis/1", "target": {"user": "reader", "key": "marker"}})
        self.assertEqual(result, ("redis/1", False))
