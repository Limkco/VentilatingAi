import json
import os
import tempfile
import unittest
from datetime import datetime,timezone
from pathlib import Path
from unittest.mock import patch

from ventilating_ai.i18n import configure_plain_text,default_language,normalize_language,translate
from ventilating_ai.client import friendly_api_error
from ventilating_ai.http_client import ApiClientError
from ventilating_ai.telemetry import TelemetrySettings,build_crash_payload,report_uncaught_exception


class InternationalizationTests(unittest.TestCase):
    def test_language_aliases_fallback_and_bilingual_errors(self):
        self.assertEqual(normalize_language("zh-CN"),"zh")
        self.assertEqual(normalize_language("en-GB"),"en")
        self.assertEqual(normalize_language("fr"),"en")
        self.assertIn("Protocol",translate("protocol_upgrade","en"))
        self.assertIn("协议",translate("protocol_upgrade","zh"))
        error=ApiClientError("VAI-1426 HTTP 426: protocol required")
        self.assertIn("Protocol",friendly_api_error(error,"en"))
        self.assertIn("协议",friendly_api_error(error,"zh"))
        self.assertIn(default_language(),("en","zh"))

    def test_plain_mode_disables_color_environment(self):
        previous={name:os.environ.get(name) for name in ("NO_COLOR","TERM")}
        try:
            configure_plain_text(True)
            self.assertEqual(os.environ["NO_COLOR"],"1")
            self.assertEqual(os.environ["TERM"],"dumb")
        finally:
            for name,value in previous.items():
                if value is None: os.environ.pop(name,None)
                else: os.environ[name]=value


class TelemetryTests(unittest.TestCase):
    def test_default_off_never_makes_network_request(self):
        with tempfile.TemporaryDirectory() as directory:
            config=Path(directory)/"telemetry.json"
            with patch("ventilating_ai.telemetry.urlopen") as send:
                self.assertFalse(report_uncaught_exception("client",RuntimeError("secret prompt"),config))
                send.assert_not_called()

    def test_explicit_opt_in_sends_only_allowlisted_anonymous_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            config=TelemetrySettings(Path(directory)/"telemetry.json")
            config.enable("https://telemetry.example.invalid/crashes")
            self.assertTrue(config.load()["enabled"])
            error=RuntimeError("secret prompt /home/alice/private.txt")
            payload=build_crash_payload("client",error,datetime(2026,12,16,tzinfo=timezone.utc))
            self.assertEqual(payload["date_utc"],"2026-12-16")
            self.assertEqual(payload["exception_class"],"RuntimeError")
            self.assertNotIn("secret",json.dumps(payload))
            self.assertNotIn("alice",json.dumps(payload))
            allowed={"schema_version","event","component","app_version","python_version",
                     "platform_family","exception_class","error_code","date_utc"}
            self.assertEqual(set(payload),allowed)
            response=type("Response",(),{"status":204,"__enter__":lambda self:self,"__exit__":lambda *args:None})()
            with patch("ventilating_ai.telemetry.urlopen",return_value=response) as send:
                self.assertTrue(report_uncaught_exception("client",error,config.path))
                request=send.call_args.args[0]
                sent=json.loads(request.data.decode("utf-8"))
                self.assertEqual(set(sent),allowed)
                self.assertEqual(request.full_url,"https://telemetry.example.invalid/crashes")

    def test_disable_and_non_https_endpoint_never_upload(self):
        with tempfile.TemporaryDirectory() as directory:
            settings=TelemetrySettings(Path(directory)/"telemetry.json")
            with self.assertRaises(ValueError):
                settings.enable("http://collector.example/crashes")
            settings.enable("https://collector.example/crashes")
            settings.disable()
            self.assertFalse(settings.load()["enabled"])
            with patch("ventilating_ai.telemetry.urlopen") as send:
                self.assertFalse(report_uncaught_exception("worker",ValueError("secret"),settings.path))
                send.assert_not_called()

    def test_keyboard_interrupt_is_not_reported_as_a_crash(self):
        with tempfile.TemporaryDirectory() as directory:
            settings=TelemetrySettings(Path(directory)/"telemetry.json")
            settings.enable("https://telemetry.example.invalid/crashes")
            with patch("ventilating_ai.telemetry.urlopen") as send:
                self.assertFalse(report_uncaught_exception("client",KeyboardInterrupt(),settings.path))
                send.assert_not_called()

    def test_disable_recovers_from_corrupt_preference_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"telemetry.json"
            path.write_text("invalid",encoding="utf-8")
            settings=TelemetrySettings(path)
            settings.disable()
            self.assertFalse(settings.load()["enabled"])


if __name__=="__main__":
    unittest.main()
