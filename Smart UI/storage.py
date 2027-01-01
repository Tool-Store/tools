"""Saves apps through Tool Store's Dev API, which keeps them in Firestore."""

from datetime import date, datetime
from typing import Any

import httpx
from pydantic import BaseModel

from answers import Answer
from formulas import Tree
from recipe import Recipe
from toolstore_client import ToolStoreClient, ToolStoreError
from visitor_page import VisitorPage


class SavedResponse(BaseModel):
    id: str
    answers: dict[str, Answer]
    submitted_at: datetime


class SavedApp(BaseModel):
    app_id: str
    recipe: Recipe
    values: dict[str, Answer]
    responses: list[SavedResponse]
    response_count: int
    is_shared: bool
    shows_entries: bool


class SharedApp(BaseModel):
    """What someone with a link gets."""

    # Already checked when it was shared; without its private blocks it might not pass again.
    recipe: dict[str, Any]
    formulas: dict[str, Tree]
    responses: list[SavedResponse]
    response_count: int
    shows_entries: bool


class AppSummary(BaseModel):
    app_id: str
    title: str
    removal_date: date | None = None


class ShareLink(BaseModel):
    token: str
    link: str


class AppStore:
    """The signed-in user's apps, and apps opened through a share link."""

    def __init__(self, client: ToolStoreClient) -> None:
        self._client = client

    def create_app(self, recipe: Recipe) -> SavedApp:
        return _app(self._client.as_user("POST", "/smart-ui/apps", {"recipe": _plain(recipe)}))

    def list_apps(self) -> list[AppSummary]:
        return [AppSummary(**app) for app in self._client.as_user("GET", "/smart-ui/apps").json()]

    def get_app(self, app_id: str) -> SavedApp:
        return _app(self._client.as_user("GET", f"/smart-ui/apps/{_part(app_id)}"))

    def save_recipe(self, app_id: str, recipe: Recipe, page: VisitorPage | None) -> SavedApp:
        """`page` replaces what visitors see; without one, a shared app's link closes."""
        body = {"recipe": _plain(recipe), "visitor_page": _plain(page) if page else None}
        return _app(self._client.as_user("PUT", f"/smart-ui/apps/{_part(app_id)}/recipe", body))

    def save_values(self, app_id: str, values: dict[str, Answer]) -> None:
        self._client.as_user("PUT", f"/smart-ui/apps/{_part(app_id)}/values", {"values": values})

    def delete_app(self, app_id: str) -> None:
        self._client.as_user("DELETE", f"/smart-ui/apps/{_part(app_id)}")

    def add_response(self, app_id: str, answers: dict[str, Answer]) -> SavedApp:
        return _app(self._client.as_user("POST", f"/smart-ui/apps/{_part(app_id)}/responses", {"answers": answers}))

    def save_response(self, app_id: str, response_id: str, answers: dict[str, Answer]) -> SavedApp:
        path = f"/smart-ui/apps/{_part(app_id)}/responses/{_part(response_id)}"
        return _app(self._client.as_user("PUT", path, {"answers": answers}))

    def delete_response(self, app_id: str, response_id: str) -> SavedApp:
        return _app(self._client.as_user("DELETE", f"/smart-ui/apps/{_part(app_id)}/responses/{_part(response_id)}"))

    def clear_app(self, app_id: str) -> SavedApp:
        """Remove everything entered into an app, but keep the app."""
        return _app(self._client.as_user("DELETE", f"/smart-ui/apps/{_part(app_id)}/responses"))

    def share_app(self, app_id: str, page: VisitorPage, *, shows_entries: bool, emails_owner: bool) -> ShareLink:
        """A new link; an earlier link stops working."""
        path = f"/smart-ui/apps/{_part(app_id)}/share"
        body = {"shows_entries": shows_entries, "emails_owner": emails_owner, "visitor_page": _plain(page)}
        return ShareLink(**self._client.as_user("PUT", path, body).json())

    def stop_sharing(self, app_id: str) -> SavedApp:
        return _app(self._client.as_user("DELETE", f"/smart-ui/apps/{_part(app_id)}/share"))

    def get_shared_app(self, token: str) -> SharedApp:
        return SharedApp(**self._client.as_visitor("GET", f"/smart-ui/shared/{_part(token)}").json())

    def add_shared_response(self, token: str, answers: dict[str, Any]) -> SharedApp:
        path = f"/smart-ui/shared/{_part(token)}/responses"
        return SharedApp(**self._client.as_visitor("POST", path, {"answers": answers}).json())


def _app(response: httpx.Response) -> SavedApp:
    return SavedApp(**response.json())


def _plain(content: Recipe | VisitorPage) -> dict[str, Any]:
    return content.model_dump(mode="json")


def _part(value: str) -> str:
    """An id sent by an assistant or visitor must stay one part of the address."""
    if not value or not value.replace("-", "").replace("_", "").isalnum() or not value.isascii():
        raise ToolStoreError("That app or link doesn't exist.", 404)
    return value
