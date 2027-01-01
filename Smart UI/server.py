"""Smart UI MCP server: registers the MCP functions and the UI page; each function delegates to AppService."""

import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

import uvicorn
from anyio import to_thread
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field, ValidationError
from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp

from apps import AppService, AppView
from blocks import Block, FieldId, Scalar
from constants import UI_MIME_TYPE, UI_RESOURCE_URI
from guide import BUILD_GUIDE
from recipe import Accent, Recipe
from share_page import register_share_page
from sharing import ShareService
from storage import AppStore, AppSummary
from toolstore_client import ToolStoreClient

UI_FILE = Path(__file__).parent / "ui_dist" / "index.html"
SHOWS_UI = {"ui": {"resourceUri": UI_RESOURCE_URI}}
ONLY_FOR_UI = {"ui": {"visibility": ["app"]}}

AppIdArg = Annotated[str, Field(description="The app_id returned by create_app or list_my_apps.")]
ResponseIdArg = Annotated[str, Field(description="The response_id shown by open_app.")]
AnswersArg = Annotated[dict[str, Any], Field(description="Answer for each input id, e.g. {'player_name': 'Ravi'}.")]
TitleArg = Annotated[str, Field(description="Short name shown at the top, e.g. 'Friday Poker Night'.")]
BlocksArg = Annotated[list[Block], Field(description="What the app is made of, from top to bottom.")]
VariablesArg = Annotated[dict[FieldId, Scalar], Field(description="Values that buttons change, with their start values.")]
ResponsesTitleArg = Annotated[str, Field(description="Heading for the saved entries, e.g. 'Players'.")]
# Described in words, because repeating create_app's block list would double what is sent with every chat.
RecipeArg = Annotated[
    dict[str, Any],
    Field(
        description="The whole recipe from open_app with the change made: title, blocks, variables, responses_title "
        "and accent, in the same format as create_app."
    ),
]
AccentArg = Annotated[Accent, Field(description="Colour of buttons and highlights; pick one that suits the topic.")]

VisitorsSeeEntriesArg = Annotated[
    bool, Field(description="Let everyone with the link see all entries, e.g. for a poll. Keep it off for personal details.")
]
EmailMeArg = Annotated[
    bool,
    Field(description="Email the user, at most once an hour, when someone adds an entry. Turn it on only if they ask for it."),
]


def _result(text: str, view: AppView | None = None) -> CallToolResult:
    structured = view.model_dump(mode="json") if view else None
    return CallToolResult(content=[TextContent(type="text", text=text)], structuredContent=structured)


async def _show(action: Callable[[], AppView]) -> CallToolResult:
    """Run an action and return its app; a rule it breaks becomes an error the user can act on."""
    return await _guard(lambda: _app_result(action()))


def _app_result(view: AppView) -> CallToolResult:
    return _result(view.as_text(), view)


def _summary_line(app: AppSummary) -> str:
    line = f"- {app.title} (app_id: {app.app_id})"
    if app.removal_date:
        line += f". Unused, so it will be removed on {app.removal_date:%d %B %Y}. Opening it keeps it. Tell the user."
    return line


async def _guard(action: Callable[[], CallToolResult]) -> CallToolResult:
    try:
        # In a thread, because saving waits for the network.
        return await to_thread.run_sync(action)
    except ValidationError as error:
        message = " ".join(_explain(detail) for detail in error.errors())
    except ValueError as error:
        message = str(error)
    return CallToolResult(content=[TextContent(type="text", text=message)], isError=True)


def _explain(detail: dict[str, Any]) -> str:
    if detail["type"] == "value_error":
        return detail["msg"].removeprefix("Value error, ")
    place = ".".join(str(part) for part in detail["loc"])
    return f"{place}: {detail['msg']}."


def _register_app_tools(server: FastMCP, apps: AppService) -> None:
    @server.tool(meta=SHOWS_UI, description=BUILD_GUIDE)
    async def create_app(
        title: TitleArg,
        blocks: BlocksArg,
        variables: VariablesArg = {},  # noqa: B006 - never changed, and None would complicate the schema
        responses_title: ResponsesTitleArg = "Responses",
        accent: AccentArg = "blue",
    ) -> CallToolResult:
        return await _show(lambda: apps.create(_recipe(title, blocks, variables, responses_title, accent)))

    @server.tool(meta=SHOWS_UI)
    async def update_app(app_id: AppIdArg, recipe: RecipeArg) -> CallToolResult:
        """Change a saved app, such as adding a field. Call open_app first to get its recipe. Keep the ids of existing
        inputs, so saved entries still show."""
        return await _show(lambda: apps.update(app_id, Recipe.model_validate(recipe)))

    @server.tool(meta=SHOWS_UI, annotations=ToolAnnotations(readOnlyHint=True))
    async def open_app(app_id: AppIdArg) -> CallToolResult:
        """Show a saved app again with everything entered so far."""
        return await _show(lambda: apps.open(app_id))

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True))
    async def list_my_apps() -> CallToolResult:
        """List the user's saved apps with their app_id. Use it to find an app the user mentions by name."""

        def list_apps() -> CallToolResult:
            return _result("\n".join(_summary_line(app) for app in apps.list_all()) or "You have no saved apps yet.")

        return await _guard(list_apps)

    @server.tool(annotations=ToolAnnotations(destructiveHint=True))
    async def reset_app(app_id: AppIdArg) -> CallToolResult:
        """Remove everything entered into an app but keep the app. This can't be undone, so ask the user first."""
        return await _show(lambda: apps.reset(app_id))

    @server.tool(annotations=ToolAnnotations(destructiveHint=True))
    async def delete_app(app_id: AppIdArg) -> CallToolResult:
        """Delete an app and all its saved entries. This can't be undone, so ask the user first."""
        return await _guard(lambda: _result(f"Deleted '{apps.delete(app_id)}' and its saved entries."))


def _recipe(title: str, blocks: list[Block], variables: dict[str, Scalar], responses_title: str, accent: Accent) -> Recipe:
    return Recipe(title=title, blocks=blocks, variables=variables, responses_title=responses_title, accent=accent)


def _register_entry_tools(server: FastMCP, apps: AppService) -> None:
    @server.tool()
    async def submit_response(app_id: AppIdArg, answers: AnswersArg) -> CallToolResult:
        """Save one filled-in entry to an app."""
        return await _show(lambda: apps.submit(app_id, answers))

    @server.tool()
    async def update_response(app_id: AppIdArg, response_id: ResponseIdArg, answers: AnswersArg) -> CallToolResult:
        """Change some answers of one saved entry; answers you leave out stay as they are."""
        return await _show(lambda: apps.update_response(app_id, response_id, answers))

    @server.tool(annotations=ToolAnnotations(destructiveHint=True))
    async def remove_response(app_id: AppIdArg, response_id: ResponseIdArg) -> CallToolResult:
        """Remove one saved entry. This can't be undone, so ask the user first."""
        return await _show(lambda: apps.remove_response(app_id, response_id))

    @server.tool(meta=ONLY_FOR_UI)
    async def save_values(app_id: AppIdArg, values: dict[str, Any]) -> CallToolResult:
        """Used by the app page to remember its current values. Assistants don't need it."""

        def save() -> CallToolResult:
            apps.save_values(app_id, values)
            return _result("Saved.")

        return await _guard(save)


def _register_share_tools(server: FastMCP, shares: ShareService) -> None:
    @server.tool()
    async def share_app(
        app_id: AppIdArg, visitors_see_entries: VisitorsSeeEntriesArg = False, email_me: EmailMeArg = False
    ) -> CallToolResult:
        """Make a link so other people can open the app without an account and add entries. They can't change, reset or
        delete anything. Making a new link stops the old one. Share only when the user asks, and give them the link."""

        def share() -> CallToolResult:
            view = shares.share(app_id, shows_entries=visitors_see_entries, emails_owner=email_me)
            seen = "can" if visitors_see_entries else "can't"
            return _result(f"Link to '{view.recipe.title}': {view.share_link}\nVisitors {seen} see saved entries.", view)

        return await _guard(share)

    @server.tool()
    async def stop_sharing(app_id: AppIdArg) -> CallToolResult:
        """Turn off an app's link. The app and its entries stay."""
        return await _guard(lambda: _result("The link no longer works.", shares.stop(app_id)))


def _register_ui(server: FastMCP, page: str) -> None:
    @server.resource(UI_RESOURCE_URI, name="Smart UI app", mime_type=UI_MIME_TYPE, meta={"ui": {"prefersBorder": False}})
    def app_page() -> str:
        return page


def create_server(store: AppStore, local_url: str = "") -> FastMCP:
    # Nothing is kept between requests, so a restart never breaks an open chat.
    server = FastMCP("smart-ui", host=os.getenv("MCP_HOST", "127.0.0.1"), stateless_http=True)
    apps = AppService(store)
    shares = ShareService(store, local_url)
    page = UI_FILE.read_text(encoding="utf-8")
    _register_app_tools(server, apps)
    _register_entry_tools(server, apps)
    _register_share_tools(server, shares)
    _register_ui(server, page)
    register_share_page(server, shares, page)
    return server


def _allow_browser_origins(app: ASGIApp) -> ASGIApp:
    origins = [origin.strip() for origin in os.getenv("SMART_UI_ALLOWED_ORIGINS", "").split(",") if origin.strip()]
    return CORSMiddleware(app, allow_origins=origins, allow_methods=["GET", "POST"], allow_headers=["*"]) if origins else app


def _require_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} is not set. Copy .env.example to .env and fill it in.")
    return value


def main() -> None:
    load_dotenv()
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper())
    store = AppStore(ToolStoreClient(_require_env("TOOLSTORE_API_BASE")))
    server = create_server(store, os.getenv("SMART_UI_LOCAL_URL", "").strip())
    app = _allow_browser_origins(server.streamable_http_app())
    uvicorn.run(app, host=server.settings.host, port=int(os.getenv("MCP_PORT", "8000")))


if __name__ == "__main__":
    main()
