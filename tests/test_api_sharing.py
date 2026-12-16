"""Shareable-link API request contract tests."""

from unittest.mock import patch

from pydrime.api import DrimeClient


class TestShareableLinkOperations:
    """Tests for shareable-link request contracts."""

    @patch("pydrime.api.DrimeClient._request")
    def test_get_shareable_link_uses_exact_request(self, mock_request):
        """Assert the get operation's method and documented path."""
        response = {"status": "success", "link": {"hash": "share-hash"}}
        mock_request.return_value = response

        client = DrimeClient(api_key="test_key")

        assert client.get_shareable_link(123) == response
        mock_request.assert_called_once_with("GET", "/file-entries/123/shareable-link")

    @patch("pydrime.api.DrimeClient._request")
    def test_create_shareable_link_uses_exact_request(self, mock_request):
        """Assert the create operation's method, path, and JSON body."""
        response = {"status": "success", "link": {"hash": "share-hash"}}
        mock_request.return_value = response
        expires_at = "2026-12-31T23:59:59Z"
        client = DrimeClient(api_key="test_key")

        assert (
            client.create_shareable_link(
                123,
                password="secret",
                expires_at=expires_at,
                allow_edit=True,
                allow_download=False,
            )
            == response
        )
        mock_request.assert_called_once_with(
            "POST",
            "/file-entries/123/shareable-link",
            json={
                "allow_edit": True,
                "allow_download": False,
                "password": "secret",
                "expires_at": expires_at,
            },
        )

    @patch("pydrime.api.DrimeClient._request")
    def test_update_shareable_link_uses_exact_request_and_existing_casing(
        self, mock_request
    ):
        """Preserve update-body casing pending live compatibility evidence."""
        response = {"status": "success", "link": {"hash": "share-hash"}}
        mock_request.return_value = response
        expires_at = "2026-12-31T23:59:59Z"
        client = DrimeClient(api_key="test_key")

        assert (
            client.update_shareable_link(
                123,
                password="secret",
                expires_at=expires_at,
                allow_edit=False,
                allow_download=True,
            )
            == response
        )
        mock_request.assert_called_once_with(
            "PUT",
            "/file-entries/123/shareable-link",
            json={
                "password": "secret",
                "expires_at": expires_at,
                "allow_edit": False,
                "allow_download": True,
            },
        )

    @patch("pydrime.api.DrimeClient._request")
    def test_delete_shareable_link_uses_exact_request(self, mock_request):
        """Assert the delete operation's method and documented path."""
        response = {"status": "success"}
        mock_request.return_value = response
        client = DrimeClient(api_key="test_key")

        assert client.delete_shareable_link(123) == response
        mock_request.assert_called_once_with(
            "DELETE", "/file-entries/123/shareable-link"
        )

    @patch("pydrime.api.DrimeClient._request")
    def test_unshare_entry_uses_documented_post_request(self, mock_request):
        """Assert unsharing uses the documented method, path, and body."""
        response = {"status": "success", "users": []}
        mock_request.return_value = response
        client = DrimeClient(api_key="test_key")

        assert client.unshare_entry(123, 456) == response
        mock_request.assert_called_once_with(
            "POST",
            "/file-entries/123/unshare",
            json={"userId": 456},
        )
