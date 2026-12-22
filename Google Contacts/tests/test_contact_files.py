import csv
import io

import pytest
import vobject

from contact_files import decode_vcf_text, people_to_csv, people_to_vcf, read_vcards, vcard_to_person


def _csv_rows(people):
    return list(csv.DictReader(io.StringIO(people_to_csv(people).decode("utf-8"))))


def _vcf_lines(people):
    return people_to_vcf(people).decode("utf-8").splitlines()


def _card(body):
    return read_vcards(f"BEGIN:VCARD\nVERSION:3.0\n{body}\nEND:VCARD\n")[0]


# ------------------------
# Export
# ------------------------
def test_vcf_export_handles_first_name_only_contact():
    lines = _vcf_lines([{"names": [{"givenName": "Mom"}]}])
    assert "FN:Mom" in lines


def test_vcf_export_keeps_every_email_and_phone():
    person = {
        "names": [{"givenName": "A", "familyName": "B"}],
        "emailAddresses": [{"value": "a@x.com"}, {"value": "b@x.com"}],
        "phoneNumbers": [{"value": "111"}, {"value": "222"}],
    }
    lines = _vcf_lines([person])
    assert [line for line in lines if line.startswith("EMAIL")] == [
        "EMAIL;TYPE=INTERNET:a@x.com",
        "EMAIL;TYPE=INTERNET:b@x.com",
    ]
    assert [line for line in lines if line.startswith("TEL")] == ["TEL;TYPE=CELL:111", "TEL;TYPE=CELL:222"]


def test_vcf_export_falls_back_to_display_or_company_name():
    lines = _vcf_lines([{"names": [{"displayName": "Dr. X"}]}, {"organizations": [{"name": "Acme"}]}, {}])
    assert {"FN:Dr. X", "FN:Acme", "FN:Unnamed"} <= set(lines)


def test_vcf_export_writes_text_birthday_only_when_it_is_a_date():
    lines = _vcf_lines([{"birthdays": [{"text": "15 Aug"}]}, {"birthdays": [{"date": {"month": 8, "day": 15}}]}])
    assert [line for line in lines if line.startswith("BDAY")] == ["BDAY:--08-15"]


def test_csv_export_handles_text_birthday_and_company_only_contact():
    rows = _csv_rows([{"birthdays": [{"text": "15 Aug"}]}, {"organizations": [{"name": "Acme"}]}])
    assert rows[0]["birthday"] == "15 Aug"
    assert rows[1]["organization"] == "Acme"


def test_csv_export_joins_multiple_emails_and_phones():
    row = _csv_rows([{"emailAddresses": [{"value": "a@x.com"}, {"value": "b@x.com"}]}])[0]
    assert row["emails"] == "a@x.com;b@x.com"


def test_exported_vcf_imports_back_with_same_details():
    person = {
        "names": [{"givenName": "Jane", "familyName": "Doe"}],
        "emailAddresses": [{"value": "j@x.com"}],
        "phoneNumbers": [{"value": "+91 98765 43210"}],
        "birthdays": [{"date": {"month": 8, "day": 15}}],
        "biographies": [{"value": "Met at work"}],
    }
    imported, _ = vcard_to_person(read_vcards(people_to_vcf([person]).decode("utf-8"))[0])
    assert imported["names"] == [{"givenName": "Jane", "familyName": "Doe"}]
    assert imported["emailAddresses"] == [{"value": "j@x.com"}]
    assert imported["phoneNumbers"] == [{"value": "+91 98765 43210"}]
    assert imported["birthdays"] == [{"date": {"month": 8, "day": 15}}]
    assert imported["biographies"] == [{"value": "Met at work"}]


# ------------------------
# Import
# ------------------------
@pytest.mark.parametrize(
    "bday_line, expected",
    [
        ("BDAY:1990-08-15", {"year": 1990, "month": 8, "day": 15}),
        ("BDAY:19900815", {"year": 1990, "month": 8, "day": 15}),
        ("BDAY:--0815", {"month": 8, "day": 15}),
        ("BDAY:1990-08-15T00:00:00Z", {"year": 1990, "month": 8, "day": 15}),
        ("BDAY;X-APPLE-OMIT-YEAR=1604:1604-08-15", {"month": 8, "day": 15}),
    ],
)
def test_import_reads_common_birthday_formats(bday_line, expected):
    person, _ = vcard_to_person(_card(f"N:Doe;Jane;;;\nFN:Jane Doe\n{bday_line}"))
    assert person["birthdays"] == [{"date": expected}]


def test_import_uses_display_name_when_card_has_no_n_field():
    person, _ = vcard_to_person(_card("FN:Only Fn Name\nTEL:123"))
    assert person["names"] == [{"givenName": "Only Fn Name"}]


def test_import_keeps_all_emails_phones_and_company():
    card = _card("N:Doe;Jane;;;\nEMAIL:a@x.com\nEMAIL:b@x.com\nTEL:1\nTEL:2\nORG:Acme;Sales\nTITLE:Lead")
    person, _ = vcard_to_person(card)
    assert person["emailAddresses"] == [{"value": "a@x.com"}, {"value": "b@x.com"}]
    assert person["phoneNumbers"] == [{"value": "1"}, {"value": "2"}]
    assert person["organizations"] == [{"name": "Acme", "title": "Lead"}]


def test_import_rejects_card_with_bad_birthday_or_no_details():
    with pytest.raises(ValueError, match="Birthday"):
        vcard_to_person(_card("FN:Jane\nBDAY:not-a-date"))
    with pytest.raises(ValueError, match="nothing|no name"):
        vcard_to_person(_card("VERSION:3.0"))


def test_import_takes_only_https_photo_links():
    assert vcard_to_person(_card("FN:A\nPHOTO;VALUE=uri:https://x.com/a.jpg"))[1] == "https://x.com/a.jpg"
    assert vcard_to_person(_card("FN:A\nPHOTO;VALUE=uri:http://x.com/a.jpg"))[1] is None


def test_read_vcards_rejects_empty_and_non_vcard_files():
    with pytest.raises(ValueError, match="no contacts"):
        read_vcards("")
    with pytest.raises(ValueError, match="could not be read as vCard"):
        read_vcards("hello")


def test_decode_vcf_text_reads_utf8_with_bom_and_old_windows_files():
    assert decode_vcf_text("\ufeffFN:आरव".encode("utf-8")) == "FN:आरव"
    assert decode_vcf_text("FN:José".encode("cp1252")) == "FN:José"


def test_vcard_object_from_vobject_is_supported_directly():
    card = vobject.readOne("BEGIN:VCARD\nVERSION:3.0\nN:Doe;Jane;;;\nEND:VCARD\n")
    assert vcard_to_person(card)[0]["names"] == [{"givenName": "Jane", "familyName": "Doe"}]
