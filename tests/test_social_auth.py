from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from typing import Self
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from app import webapp


class MockResponse:
    def __init__(self, payload: dict, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError("provider HTTP error")

    def json(self) -> dict:
        return self._payload


class MockAsyncClient:
    def __init__(self, responses: dict[str, dict]) -> None:
        self.responses = responses

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def post(self, url: str, **kwargs) -> MockResponse:
        return MockResponse(self.responses[url])

    async def get(self, url: str, **kwargs) -> MockResponse:
        return MockResponse(self.responses[url])


class SocialAuthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        webapp.init(Path(self.tmp.name))
        self.client = TestClient(webapp._web().app)

    def tearDown(self) -> None:
        self.client.close()
        webapp.close_stores()
        self.tmp.cleanup()

    def _start_state(self, provider: str, env: dict[str, str]) -> tuple[dict, str]:
        with patch.dict(os.environ, env, clear=False):
            response = self.client.get(
                f"/auth/social/{provider}/start?role=creator&mode=signup",
                follow_redirects=False,
            )
        location = urlparse(response.headers["location"])
        state = parse_qs(location.query)["state"][0]
        return parse_qs(location.query), state

    def test_unconfigured_provider_states_return_503(self) -> None:
        for provider in ("google", "apple", "x", "facebook"):
            with self.subTest(provider=provider):
                response = self.client.get(
                    f"/auth/social/{provider}/start?role=creator",
                    follow_redirects=False,
                )
                self.assertEqual(response.status_code, 503)

    def test_google_callback_persists_provider_identity_and_profile(self) -> None:
        env = {
            "GOOGLE_CLIENT_ID": "google-client",
            "GOOGLE_CLIENT_SECRET": "google-secret",
        }
        _params, state = self._start_state("google", env)
        responses = {
            "https://oauth2.googleapis.com/token": {"access_token": "google-token"},
            "https://www.googleapis.com/oauth2/v3/userinfo": {
                "sub": "google-sub-1", "name": "Google Creator",
                "email": "google-creator@example.com",
                "picture": "https://example.test/google.png",
            },
        }
        with patch.dict(os.environ, env, clear=False), patch(
            "httpx.AsyncClient", lambda **kwargs: MockAsyncClient(responses)
        ):
            response = self.client.get(
                "/auth/social/google/callback",
                params={"code": "google-code", "state": state},
                follow_redirects=False,
            )
        self.assertEqual(response.status_code, 303)
        user = webapp.accounts.by_email("google-creator@example.com")
        self.assertIsNotNone(user)
        identity = webapp.accounts.provider_identity("google", "google-sub-1")
        self.assertIsNotNone(identity)
        creator = webapp.market.creator_by_user(user["id"])
        self.assertEqual(creator["display_name"], "Google Creator")
        self.assertEqual(creator["profile_picture_url"], "https://example.test/google.png")

    def test_x_callback_persists_x_identity(self) -> None:
        env = {"X_CLIENT_ID": "x-client", "X_CLIENT_SECRET": "x-secret"}
        _params, state = self._start_state("x", env)
        responses = {
            "https://api.x.com/2/oauth2/token": {"access_token": "x-token"},
            "https://api.x.com/2/users/me": {
                "data": {"id": "x-sub-1", "name": "X Creator",
                         "username": "xcreator", "profile_image_url": "https://example.test/x.png"}
            },
        }
        with patch.dict(os.environ, env, clear=False), patch(
            "httpx.AsyncClient", lambda **kwargs: MockAsyncClient(responses)
        ):
            response = self.client.get(
                "/auth/social/x/callback",
                params={"code": "x-code", "state": state},
                follow_redirects=False,
            )
        self.assertEqual(response.status_code, 303)
        identity = webapp.accounts.provider_identity("x", "x-sub-1")
        self.assertIsNotNone(identity)

    def test_facebook_callback_persists_provider_identity_and_profile(self) -> None:
        env = {"FACEBOOK_APP_ID": "facebook-app", "FACEBOOK_APP_SECRET": "facebook-secret"}
        _, state = self._start_state("facebook", env)
        responses = {
            "https://graph.facebook.com/v21.0/oauth/access_token": {"access_token": "facebook-token"},
            "https://graph.facebook.com/v21.0/me": {
                "id": "facebook-sub-1", "name": "Facebook Creator",
                "email": "facebook-creator@example.com",
                "picture": {"data": {"url": "https://example.test/facebook.png"}},
            },
        }
        with patch.dict(os.environ, env, clear=False), patch(
            "httpx.AsyncClient", lambda **kwargs: MockAsyncClient(responses)
        ):
            response = self.client.get(
                "/auth/social/facebook/callback",
                params={"code": "facebook-code", "state": state},
                follow_redirects=False,
            )
        self.assertEqual(response.status_code, 303)
        user = webapp.accounts.by_email("facebook-creator@example.com")
        self.assertIsNotNone(user)
        self.assertIsNotNone(webapp.accounts.provider_identity("facebook", "facebook-sub-1"))

    def test_apple_callback_persists_provider_identity_and_profile(self) -> None:
        env = {
            "APPLE_CLIENT_ID": "com.example.instastorygo",
            "APPLE_TEAM_ID": "APPLETEAM",
            "APPLE_KEY_ID": "APPLEKEY",
            "APPLE_PRIVATE_KEY": "test-private-key",
        }
        _, state = self._start_state("apple", env)
        responses = {
            "https://appleid.apple.com/auth/token": {"id_token": "header.payload.signature"},
            "https://appleid.apple.com/auth/keys": {"keys": []},
        }

        class SigningKey:
            key = "public-key"

        class JWKClient:
            def __init__(self, url: str) -> None:
                pass

            def get_signing_key_from_jwt(self, token: str) -> SigningKey:
                return SigningKey()

        with patch.dict(os.environ, env, clear=False), patch(
            "httpx.AsyncClient", lambda **kwargs: MockAsyncClient(responses)
        ), patch("jwt.encode", return_value="apple-client-secret"), patch(
            "jwt.PyJWKClient", JWKClient
        ), patch("jwt.decode", return_value={
            "sub": "apple-sub-1", "email": "apple-creator@example.com"
        }):
            response = self.client.post(
                "/auth/social/apple/callback",
                data={
                    "code": "apple-code",
                    "state": state,
                    "user": '{"name":{"firstName":"Apple","lastName":"Creator"}}',
                },
                follow_redirects=False,
            )
        self.assertEqual(response.status_code, 303)
        user = webapp.accounts.by_email("apple-creator@example.com")
        self.assertIsNotNone(user)
        self.assertIsNotNone(webapp.accounts.provider_identity("apple", "apple-sub-1"))

    def test_bad_state_is_rejected(self) -> None:
        env = {"GOOGLE_CLIENT_ID": "google-client", "GOOGLE_CLIENT_SECRET": "google-secret"}
        self._start_state("google", env)
        response = self.client.get(
            "/auth/social/google/callback",
            params={"code": "google-code", "state": "wrong-state"},
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 400)

    def test_duplicate_email_is_not_silently_cross_linked(self) -> None:
        webapp.accounts.create_user(
            "existing@example.com", "password123", "creator", "Existing Creator"
        )
        env = {"GOOGLE_CLIENT_ID": "google-client", "GOOGLE_CLIENT_SECRET": "google-secret"}
        _, state = self._start_state("google", env)
        responses = {
            "https://oauth2.googleapis.com/token": {"access_token": "google-token"},
            "https://www.googleapis.com/oauth2/v3/userinfo": {
                "sub": "google-sub-new", "name": "Existing Creator",
                "email": "existing@example.com", "picture": "",
            },
        }
        with patch.dict(os.environ, env, clear=False), patch(
            "httpx.AsyncClient", lambda **kwargs: MockAsyncClient(responses)
        ):
            response = self.client.get(
                "/auth/social/google/callback",
                params={"code": "google-code", "state": state},
                follow_redirects=False,
            )
        self.assertEqual(response.status_code, 409)
        self.assertIsNone(webapp.accounts.provider_identity("google", "google-sub-new"))


if __name__ == "__main__":
    unittest.main()
