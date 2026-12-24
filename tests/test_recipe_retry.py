"""Tests for classifying recipe-lookup failures as retryable or final."""

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.philips_homeid.cloud_api import (
    CloudConnectionError,
    PhilipsCloudAPI,
)

_check = PhilipsCloudAPI._raise_if_retryable


@pytest.mark.parametrize("status", [500, 502, 503, 504, 429])
def test_retryable_statuses_raise(status):
    with pytest.raises(CloudConnectionError):
        _check(status, "Recipe lookup for 123")


@pytest.mark.parametrize("status", [400, 401, 403, 404, 410])
def test_final_statuses_do_not_raise(status):
    _check(status, "Recipe lookup for 123")


def test_message_carries_context():
    with pytest.raises(CloudConnectionError, match="Recipe lookup for 123: HTTP 503"):
        _check(503, "Recipe lookup for 123")


LINKS = {
    "autocookPrograms": {"href": "https://x/autocook{?referenceId}"},
    "profileSelfApplianceCookingMethods": {"href": "https://x/{id}/presets"},
}


def _api(statuses, links):
    """A cloud with one program and one preset, and the status of its pages."""
    pages = {
        "oneka": {"spaces": [{"backendBaseUrl": "https://x/root"}]},
        "root": {"_links": links},
        "autocook": {"_embedded": {"item": [{"referenceId": 1, "foodItem": "Fries"}]}},
        "presets": {"_embedded": {"item": [{"shortId": "p", "name": "Mine"}]}},
    }

    @asynccontextmanager
    async def get(url, **_kwargs):
        page = url.partition("?")[0].rpartition("/")[2]
        body = AsyncMock(return_value=pages[page])
        yield MagicMock(status=statuses.get(page, 200), json=body)

    api = PhilipsCloudAPI()
    api._get_session = AsyncMock(return_value=MagicMock(get=get))
    return api


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("statuses", "links", "programs", "presets"),
    [
        ({}, LINKS, {"1": "Fries"}, ["Mine"]),
        # There is nothing.
        ({}, {}, {}, []),
        ({}, {"other": {}}, {}, []),
        ({"autocook": 404, "presets": 404}, LINKS, {}, []),
        ({"autocook": 204, "presets": 204}, LINKS, {}, []),
        # The cloud does not say whether there is something.
        ({"autocook": 403, "presets": 401}, LINKS, None, None),
        ({"autocook": 406, "presets": 400}, LINKS, None, None),
        ({"root": 401}, LINKS, None, None),
        ({"oneka": 404}, LINKS, None, None),
    ],
)
async def test_a_refused_page_is_not_an_empty_one(statuses, links, programs, presets):
    api = _api(statuses, links)

    assert await api.get_autocook_programs("token") == programs

    found = await api.get_my_presets("token", "7")
    assert (found and [one["name"] for one in found]) == presets
