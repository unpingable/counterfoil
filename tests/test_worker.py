import sys
import unittest
from unittest.mock import MagicMock, patch

from reconciler.worker import redis_acl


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
