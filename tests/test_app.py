import io

import pytest
from azure.core.exceptions import ResourceNotFoundError

from app import main

GIF_BYTES = b"GIF89a" + b"\x00" * 32


class FakeTable:
    def __init__(self):
        self.rows = {}

    def create_entity(self, entity):
        self.rows[(entity["PartitionKey"], entity["RowKey"])] = dict(entity)

    def get_entity(self, partition, row):
        try:
            return dict(self.rows[(partition, row)])
        except KeyError:
            raise ResourceNotFoundError("not found")

    def update_entity(self, entity, mode=None):
        self.rows[(entity["PartitionKey"], entity["RowKey"])] = dict(entity)

    def query_entities(self, _query):
        return [dict(v) for (p, _), v in self.rows.items() if p == "gif"]


class FakeContainer:
    def __init__(self):
        self.blobs = {}

    def upload_blob(self, name, data, content_settings=None):
        self.blobs[name] = data


@pytest.fixture
def client(monkeypatch):
    tables = {"gifs": FakeTable(), "ratings": FakeTable()}
    container = FakeContainer()
    monkeypatch.setattr(main, "table_client", lambda name: tables[name])
    monkeypatch.setattr(main, "blob_container", lambda: container)
    main.app.config["TESTING"] = True
    return main.app.test_client()


def upload(client, content=GIF_BYTES, filename="chat.gif", title="Mimi", category="mignons"):
    return client.post(
        "/api/gifs",
        data={"title": title, "category": category, "gif": (io.BytesIO(content), filename)},
        content_type="multipart/form-data",
    )


def test_health(client):
    assert client.get("/health").get_json() == {"status": "ok"}


def test_home_page_is_served(client):
    assert b"MinouMignon" in client.get("/").data


def test_upload_rejects_non_gif_extension(client):
    assert upload(client, filename="chat.png").status_code == 400


def test_upload_rejects_fake_gif(client):
    assert upload(client, content=b"not a gif at all").status_code == 400


def test_upload_rejects_too_large_file(client):
    assert upload(client, content=GIF_BYTES + b"\x00" * (5 * 1024 * 1024)).status_code in (400, 413)


def test_upload_rejects_unknown_category(client):
    assert upload(client, category="chiens").status_code == 400


def test_upload_then_list(client):
    response = upload(client)
    assert response.status_code == 201
    gifs = client.get("/api/gifs").get_json()
    assert len(gifs) == 1
    assert gifs[0]["title"] == "Mimi"
    assert gifs[0]["votes"] == 0


@pytest.mark.parametrize("value", [0, 6, "5", None, True])
def test_rating_must_be_between_1_and_5(client, value):
    gif_id = upload(client).get_json()["id"]
    response = client.post(f"/api/gifs/{gif_id}/rate", json={"rating": value})
    assert response.status_code == 400


def test_rating_updates_average_and_blocks_second_vote(client):
    gif_id = upload(client).get_json()["id"]
    first = client.post(f"/api/gifs/{gif_id}/rate", json={"rating": 4})
    assert first.status_code == 200
    assert first.get_json()["rating"] == 4
    second = client.post(f"/api/gifs/{gif_id}/rate", json={"rating": 5})
    assert second.status_code == 409


def test_rating_unknown_gif_returns_404(client):
    assert client.post("/api/gifs/" + "0" * 32 + "/rate", json={"rating": 3}).status_code == 404


def test_media_rejects_invalid_id(client):
    assert client.get("/media/../secret").status_code == 404
