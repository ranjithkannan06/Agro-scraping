"""Offline contract tests for mobile provider selection."""
import importlib.util
from pathlib import Path
import sys
from types import ModuleType
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch

FILE = Path(__file__).resolve().parents[1] / "backend/src/services/notification_service.py"


class Devices:
    async def find(self, query, fields):
        for token in ["dummy-token-expo-go", "native", "native", "ExponentPushToken[ABC]"]:
            yield {"token": token}
        for number in range(100):
            yield {"token": f"ExpoPushToken[{number}]"}


class PushTests(IsolatedAsyncioTestCase):
    def setUp(self):
        firebase = ModuleType("core.firebase")
        firebase.send_push_notification = Mock(return_value=True)
        spec = importlib.util.spec_from_file_location("offline_push_service", FILE)
        self.service = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"core.firebase": firebase}):
            spec.loader.exec_module(self.service)
        self.db = {"devices": Devices()}

    async def test_provider_batches_and_deduplication(self):
        with patch.object(self.service, "_expo_batch", side_effect=lambda tokens, *_: len(tokens)) as batches:
            await self.service.notify_price_changes(self.db, [{"commodity_name": "Tomato", "price": 30}])
        self.assertEqual([len(call.args[0]) for call in batches.call_args_list], [100, 1])
        self.assertIn("Tomato", batches.call_args.args[2])
        self.service.send_push_notification.assert_called_once()
        self.assertEqual(self.service.send_push_notification.call_args.args[0], "native")

    async def test_empty_items_do_not_contact_providers(self):
        with patch.object(self.service, "_expo_batch") as batches:
            await self.service.notify_price_changes(self.db, [])
        batches.assert_not_called()
        self.service.send_push_notification.assert_not_called()
