import base64
import json
import os
import secrets
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from django.test import SimpleTestCase, override_settings

from . import github, github_app as app


def response(data, status=200):
    r = requests.Response()
    r.status_code = status
    r._content = json.dumps(data).encode()
    r._content_consumed = True
    return r


@override_settings(RDGEN_APP_ID="Iv1.example", RDGEN_APP_INSTALLATION="12345", RDGEN_REPO="sample/rdgen",
                   RDGEN_APP_ACCESS="write", GHBEARER="")
class AppTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def setUp(self):
        app._cached = None
        self.addCleanup(setattr, app, "_cached", None)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.file = Path(directory.name) / "rdgen-app.pem"
        self.file.write_bytes(self.key.private_bytes(serialization.Encoding.PEM,
                              serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
        self.enterContext(patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": directory.name}))
        self.token = "ghs_123." + secrets.token_hex(75)
        self.now = int(time.time())
        self.now_patch = self.enterContext(patch.object(app.time, "time", return_value=self.now))

    def auth_response(self, access="write"):
        return {"token": self.token, "repositories": [{"full_name": "sample/rdgen"}],
                "permissions": {"actions": access, "metadata": "read"},
                "expires_at": datetime.fromtimestamp(app.time.time()+3600, timezone.utc).isoformat()}

    @patch.object(app, "request")
    def test_signed_scoped_token_and_renewal(self, request):
        request.side_effect = lambda *a, **kw: response(self.auth_response(), 201)
        with ThreadPoolExecutor(max_workers=5) as e:
            self.assertEqual(list(e.map(lambda _: app.access_token(), range(10))), [self.token]*10)
        request.assert_called_once()
        a, kw = request.call_args
        self.assertEqual(a, ("POST", app.API + "/app/installations/12345/access_tokens"))
        self.assertFalse(kw["allow_redirects"])
        self.assertEqual(kw["json"], {"permissions": {"actions": "write"}, "repositories": ["rdgen"]})
        header, body, sig = kw["headers"]["Authorization"].split(" ")[1].split(".")
        self.key.public_key().verify(base64.urlsafe_b64decode(sig+"=="), f"{header}.{body}".encode(),
                                     padding.PKCS1v15(), hashes.SHA256())
        self.assertEqual(json.loads(base64.urlsafe_b64decode(body+"==")),
                         {"iss":"Iv1.example","iat":self.now-60,"exp":self.now+300})
        self.now_patch.return_value = self.now + 3299
        self.assertEqual(app.access_token(), self.token)
        self.assertEqual(request.call_count, 1)
        self.now_patch.return_value += 2
        self.token = secrets.token_hex(48)
        self.assertEqual(app.access_token(), self.token)
        self.assertEqual(request.call_count, 2)

    @patch.object(app, "request")
    def test_reject_scope_and_invalid_credentials(self, request):
        for changes in ({"permissions":{"actions":"write","contents":"read"}}, {"permissions":{"actions":"read"}},
                        {"repositories":[{"full_name":"other/rdgen"}]}, {"expires_at":"2020-02-01T10:30:00Z"},
                        {"token":"no"}, {"expires_at":"invalid"}):
            request.return_value = response(self.auth_response() | changes, 201)
            with self.assertRaises(app.AppError) as err:
                app.access_token()
            self.assertNotIn(self.token, str(err.exception))
        request.return_value = response({"details":self.token}, 403)
        with self.assertRaises(app.AppError) as err:
            app.access_token()
        self.assertNotIn(self.token, str(err.exception))
        self.file.unlink()
        with self.assertRaises(github.BuildError):
            github._api("GET", "runs/45")

    @override_settings(RDGEN_APP_ACCESS="read")
    @patch.object(app, "request")
    def test_archive_can_only_read(self, request):
        request.side_effect = [response(self.auth_response("read"), 201), response({"artifacts":[]})]
        self.assertEqual(github.available(1234), set())
        self.assertEqual(request.call_args_list[0].kwargs["json"]["permissions"], {"actions":"read"})
        with self.assertRaises(github.BuildError):
            github._api("POST", "workflows/example/dispatches")
        self.assertEqual(request.call_count, 2)

    @patch.object(app, "request")
    def test_401_retry_only_for_reads(self, request):
        request.side_effect = [response(self.auth_response(), 201),response({},401),
                               response(self.auth_response(), 201),response({"artifacts":[]})]
        self.assertEqual(github.available(1234), set())
        self.assertEqual(request.call_count, 4)
        request.reset_mock()
        request.side_effect = [response({},401)]
        with self.assertRaises(github.BuildError):
            github._api("POST", "workflows/example/dispatches", payload={"ref":"master"})
        request.assert_called_once()
        self.assertIsNone(app._cached)

    @patch.object(app, "request")
    def test_no_pat_or_replay_on_failure(self, request):
        request.side_effect = [response(self.auth_response(), 201), requests.Timeout(self.token)]
        with self.assertRaises(github.BuildError) as err:
            github._api("POST", "workflows/example/dispatches")
        self.assertNotIn(self.token, str(err.exception))
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args.kwargs["headers"]["Authorization"], "Bearer " + self.token)
