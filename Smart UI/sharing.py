"""Share links: people without an account can open an app and add entries, and nothing else."""

from typing import Any

from apps import AppView, build_view
from constants import SHARE_PATH
from storage import AppStore, SharedApp
from visitor_page import make_visitor_page


class ShareService:
    """Makes and stops links for owners, and serves the people who open them during a local run."""

    def __init__(self, store: AppStore, local_url: str = "") -> None:
        self._store = store
        self._local_url = local_url.rstrip("/")

    def share(self, app_id: str, *, shows_entries: bool, emails_owner: bool = False) -> AppView:
        """Make a link; an earlier link to the same app stops working."""
        app = self._store.get_app(app_id)
        page = make_visitor_page(app.recipe, shows_entries=shows_entries)
        created = self._store.share_app(app_id, page, shows_entries=shows_entries, emails_owner=emails_owner)
        # Tool Store's website opens the link; a local run opens it on this server instead.
        link = self._local_url + SHARE_PATH.format(token=created.token) if self._local_url else created.link
        return build_view(app).model_copy(update={"is_shared": True, "share_link": link})

    def stop(self, app_id: str) -> AppView:
        return build_view(self._store.stop_sharing(app_id))

    def open(self, token: str) -> dict[str, Any]:
        return _visitor_view(self._store.get_shared_app(token))

    def submit(self, token: str, answers: dict[str, Any]) -> dict[str, Any]:
        return _visitor_view(self._store.add_shared_response(token, answers))


def _visitor_view(app: SharedApp) -> dict[str, Any]:
    """The same shape as AppView, for the page."""
    return {
        "app_id": "shared",
        "values": {},
        "entry_count": app.response_count,
        "can_manage": False,
        "is_shared": False,
        "share_link": None,
        **app.model_dump(mode="json", exclude={"response_count"}),
    }
