"""The interface as visitors receive it."""

import shutil
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from precursor.api import app as api

WEB = Path(__file__).parents[1] / "web"


def test_every_visitor_gets_the_whole_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "assets").mkdir()
    shutil.copy(WEB / "index.html", tmp_path)
    for picture in (WEB / "public").iterdir():
        shutil.copy(picture, tmp_path)
    monkeypatch.setattr(api, "PAGES", tmp_path)
    app = FastAPI()
    app.add_middleware(api.GZipMiddleware, minimum_size=100)
    api._pages(app)

    with TestClient(app) as visitor:
        page = (WEB / "index.html").read_text()
        for address in ("/", "/proof", "/case/1/read", "/"):
            assert visitor.get(address).text == page
        assert visitor.get("/share.jpg").headers["content-type"] == "image/jpeg"
        assert visitor.get("/mark.svg").headers["content-type"] == "image/svg+xml"
        assert visitor.get("/api/nothing").status_code == 404
