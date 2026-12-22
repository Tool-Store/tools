import json

import server


def test_json_text_returns_real_json_with_unicode_kept():
    text = server._json_text({"ok": True, "name": "आरव", "missing": None})[0].text
    assert json.loads(text) == {"ok": True, "name": "आरव", "missing": None}


def test_upload_export_returns_download_link_not_upload_link():
    class FakeStore:
        def upload_file(self, file_name, content, content_type):
            return {"storage_path": "dev/tool/user/a.csv", "upload_url": "https://upload"}

        def get_download_url(self, file_name):
            return "https://download"

    info = server._upload_export(FakeStore(), "a.csv", b"x", "text/csv")
    assert info["download_url"] == "https://download"
    assert "upload_url" not in info


def test_server_registers_all_tools():
    names = {tool.name for tool in server.create_server()._tool_manager.list_tools()}
    assert names == {
        "create_contact",
        "create_contacts",
        "search_contacts",
        "list_contacts",
        "get_contact_details",
        "update_contact",
        "delete_contact",
        "delete_contacts",
        "find_duplicates",
        "merge_contacts",
        "list_labels",
        "manage_label",
        "update_label_members",
        "find_other_contacts",
        "save_other_contact",
        "get_todays_birthdays",
        "get_upcoming_birthdays",
        "export_contacts",
        "export_contacts_vcf",
        "import_contacts_vcf",
    }


def test_export_with_no_matches_creates_no_file(monkeypatch):
    class FakeClient:
        def find_contacts(self, contact_filter):
            return []

    monkeypatch.setattr(server, "_people_client", lambda ts: FakeClient())
    answer = server._export(object(), None, {"company": "Acme"}, "a.csv", "text/csv", lambda people: b"")
    assert answer == {
        "contacts": 0,
        "filters": {"company": "Acme"},
        "note": "No contacts matched these filters, so no file was created.",
    }
