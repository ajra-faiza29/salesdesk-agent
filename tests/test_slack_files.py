import io

from openpyxl import Workbook

from salesdesk.slack_app import ThreadStore
from salesdesk.slack_files import build_user_content, clean_message_text, file_to_text, is_supported


def test_clean_message_text():
    assert clean_message_text("<@U123ABC> build a deck ") == "build a deck"


def test_is_supported():
    assert is_supported({"name": "notes.csv", "filetype": "csv"})
    assert is_supported({"name": "model.xlsx", "filetype": "xlsx"})
    assert not is_supported({"name": "photo.png", "filetype": "png"})


def test_xlsx_to_text():
    wb = Workbook()
    wb.active.append(["seats", 120])
    buf = io.BytesIO()
    wb.save(buf)
    text = file_to_text("in.xlsx", buf.getvalue())
    assert "seats,120" in text


def test_long_files_are_truncated():
    assert "truncated" in file_to_text("big.txt", b"x" * 40_000)


def test_build_user_content_wraps_files():
    content = build_user_content("use this", [("a.csv", "x,y")], ["pic.png"])
    assert '<uploaded_file name="a.csv">\nx,y\n</uploaded_file>' in content
    assert "pic.png" in content


def test_thread_store_evicts_oldest():
    store = ThreadStore(capacity=2)
    for k in "abc":
        store.put(k, [k])
    assert store.get("a") == [] and store.get("c") == ["c"]
