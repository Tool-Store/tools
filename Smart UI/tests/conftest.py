import sys
from datetime import UTC, datetime
from itertools import count
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from recipe import Recipe
from storage import AppSummary, SavedApp, SavedResponse, SharedApp, ShareLink
from toolstore_client import ToolStoreError
from visitor_page import VisitorPage

POKER_BLOCKS = [
    {"type": "text", "text": "Friday, 8 pm."},
    {"type": "input", "id": "name", "label": "Your name"},
    {"type": "input", "id": "seats", "label": "Seats", "input_type": "number", "min_value": 1, "max_value": 4},
    {"type": "input", "id": "note", "label": "Note", "input_type": "long_text", "required": False},
    {"type": "button", "label": "Join"},
]


class FakeStore:
    """AppStore in memory. Ownership and limits are the Dev API's job and are tested there."""

    def __init__(self) -> None:
        self._numbers = count(1)
        self._apps: dict[str, SavedApp] = {}
        self._tokens: dict[str, str] = {}
        self._pages: dict[str, VisitorPage | None] = {}

    def create_app(self, recipe: Recipe) -> SavedApp:
        app_id = f"app{next(self._numbers)}"
        app = SavedApp(
            app_id=app_id, recipe=recipe, values={}, responses=[], response_count=0, is_shared=False, shows_entries=False
        )
        self._apps[app_id] = app
        return app

    def list_apps(self) -> list[AppSummary]:
        return [AppSummary(app_id=app.app_id, title=app.recipe.title) for app in self._apps.values()]

    def get_app(self, app_id: str) -> SavedApp:
        if app_id not in self._apps:
            raise ToolStoreError(f"No app with id '{app_id}'.", 404)
        return self._apps[app_id]

    def save_recipe(self, app_id: str, recipe: Recipe, page: VisitorPage | None) -> SavedApp:
        self._pages[app_id] = page
        return self._change(app_id, recipe=recipe)

    def save_values(self, app_id: str, values: dict) -> None:
        self._change(app_id, values=values)

    def delete_app(self, app_id: str) -> None:
        del self._apps[app_id]

    def add_response(self, app_id: str, answers: dict) -> SavedApp:
        saved = SavedResponse(id=f"r{next(self._numbers)}", answers=answers, submitted_at=datetime.now(UTC))
        return self._change(app_id, responses=[*self.get_app(app_id).responses, saved])

    def save_response(self, app_id: str, response_id: str, answers: dict) -> SavedApp:
        responses = self.get_app(app_id).responses
        changed = [entry.model_copy(update={"answers": answers}) if entry.id == response_id else entry for entry in responses]
        return self._change(app_id, responses=changed)

    def delete_response(self, app_id: str, response_id: str) -> SavedApp:
        return self._change(app_id, responses=[entry for entry in self.get_app(app_id).responses if entry.id != response_id])

    def clear_app(self, app_id: str) -> SavedApp:
        return self._change(app_id, responses=[], values={})

    def share_app(self, app_id: str, page: VisitorPage, *, shows_entries: bool, emails_owner: bool) -> ShareLink:
        self._pages[app_id] = page
        self._change(app_id, is_shared=True, shows_entries=shows_entries)
        self.emails_owner = emails_owner
        token = f"token{next(self._numbers)}"
        self._tokens = {token: app_id}
        return ShareLink(token=token, link=f"https://website.example/apps/{token}")

    def stop_sharing(self, app_id: str) -> SavedApp:
        self._tokens = {}
        return self._change(app_id, is_shared=False)

    def get_shared_app(self, token: str) -> SharedApp:
        page = self._pages.get(self._tokens.get(token))
        if page is None:
            raise ToolStoreError("This link doesn't work any more.", 404)
        app = self.get_app(self._tokens[token])
        return SharedApp(
            recipe=page.recipe.model_dump(mode="json"),
            formulas=page.formulas,
            responses=app.responses if app.shows_entries else [],
            response_count=app.response_count,
            shows_entries=app.shows_entries,
        )

    def add_shared_response(self, token: str, answers: dict) -> SharedApp:
        self.get_shared_app(token)
        self.add_response(self._tokens[token], answers)
        return self.get_shared_app(token)

    def _change(self, app_id: str, **fields) -> SavedApp:
        app = self.get_app(app_id).model_copy(update=fields)
        self._apps[app_id] = app.model_copy(update={"response_count": len(app.responses)})
        return self._apps[app_id]


@pytest.fixture
def poker() -> dict:
    return {"title": "Poker Night", "responses_title": "Players", "blocks": [dict(block) for block in POKER_BLOCKS]}


@pytest.fixture
def store() -> FakeStore:
    return FakeStore()
