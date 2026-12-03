import unittest
from unittest.mock import Mock, patch

from agentV2 import FirestoreNoSQLStore


class FirestoreFallbackTest(unittest.TestCase):
    def test_failed_read_and_write_leave_profile_marked_as_local(self):
        with patch.dict("os.environ", {"DISABLE_FIRESTORE": "1"}):
            store = FirestoreNoSQLStore()
        store._firestore_active = True
        store._client = Mock()
        document = store._client.collection.return_value.document.return_value
        document.get.side_effect = TimeoutError("test read failure")
        document.set.side_effect = TimeoutError("test write failure")

        with patch.dict("agentV2.IN_MEMORY_NOSQL_STORE", clear=True):
            store.update_user_session("test-only", ["cart"], ["recommendation"], "example", 21)
            profile = store.get_user_session("test-only")

        self.assertEqual(profile["nosql_source"], "in-memory-nosql-fallback")
        self.assertEqual(profile["last_cart_skus"], ["cart"])
        self.assertEqual(profile["last_recommended_skus"], ["recommendation"])
        self.assertEqual(profile["last_tokens_used"], 21)
