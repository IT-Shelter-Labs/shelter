import unittest
from unittest.mock import patch

from shelter_core import connections_api


class ObsConnectionTests(unittest.TestCase):
    @patch("shelter_core.obs.Client")
    def test_denied_version_check_reports_failure_and_closes(self, create):
        client = create.return_value
        client.request.return_value = (False, 204, {})
        data = connections_api.test({"kind": "obs"}, {})
        self.assertIs(data["ok"], False)
        self.assertIn("204", data["text"])
        self.assertNotIn("отвечает", data["text"])
        client.request.assert_called_once_with("GetVersion")
        client.close.assert_called_once_with()

    @patch("shelter_core.obs.Client")
    def test_success_reports_versions_and_closes(self, create):
        client = create.return_value
        client.request.return_value = (True, 100, {"obsVersion": "31.1", "obsWebSocketVersion": "5.5"})
        data = connections_api.test({"kind": "obs"}, {})
        self.assertIs(data["ok"], True)
        self.assertIn("31.1", data["text"])
        self.assertIn("5.5", data["text"])
        client.close.assert_called_once_with()
