"""End-to-end sync against Anki's official self-hosted sync server (same protocol as AnkiWeb)."""
import os
import socket
import subprocess
import sys
import time

import pytest

from conftest import RpcFailure, b64


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def sync_server(tmp_path):
    port = free_port()
    env = {**os.environ, "SYNC_USER1": "learner:secret-pass", "SYNC_BASE": str(tmp_path / "sync"),
           "SYNC_HOST": "127.0.0.1", "SYNC_PORT": str(port), "RUST_LOG": "error"}
    process = subprocess.Popen([sys.executable, "-m", "anki.syncserver"], env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    deadline = time.time() + 30
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                break
        except OSError:
            time.sleep(0.1)
    else:
        process.kill()
        raise RuntimeError(process.stderr.read().decode())
    yield f"http://127.0.0.1:{port}/"
    process.terminate()
    process.wait(10)


def test_full_and_incremental_sync_between_two_profiles(client, sync_server):
    client.rpc("profiles.create", name="Laptop")
    login = {"username": "learner", "password": "secret-pass", "endpoint": sync_server}
    with pytest.raises(RpcFailure) as failure:
        client.rpc("sync.login", **{**login, "password": "wrong"})
    assert failure.value.kind == "authenticationRequired"
    for profile in ("User 1", "Laptop"):
        assert client.rpc("sync.login", profile=profile, **login)["username"] == "learner"
        assert client.rpc("sync.account", profile=profile)["loggedIn"] is True

    # Desktop: some notes and a media file, then the first sync uploads everything.
    client.rpc("decks.create", name="Synced")
    note = client.rpc("notes.create", noteType={"name": "Basic"}, deck={"name": "Synced"},
                      fields={"Front": "sync me", "Back": '<img src="pic.png">'})
    client.operation("media.store", filename="pic.png", source={"data": b64(b"picture bytes")})
    first = client.rpc("sync.run")
    assert first["collectionComplete"] and first["outcome"] == "uploaded" and first["mediaComplete"]

    # Laptop is empty: its first sync downloads the collection and media.
    laptop = client.rpc("sync.run", profile="Laptop")
    assert laptop["outcome"] == "downloaded" and laptop["mediaComplete"]
    assert client.rpc("notes.search", profile="Laptop", query="sync me")["ids"] == [note["noteId"]]
    assert client.rpc("media.get", profile="Laptop", filename="pic.png")["data"] == b64(b"picture bytes")

    # Changes on the laptop come back with a normal (incremental) sync.
    client.rpc("notes.update", profile="Laptop", id=note["noteId"], patch={"fields": {"Front": "edited on laptop"}})
    added = client.rpc("notes.create", profile="Laptop", noteType={"name": "Basic"}, deck={"name": "Synced"},
                       fields={"Front": "laptop note"})
    assert client.rpc("sync.run", profile="Laptop")["outcome"] == "synced"
    assert client.rpc("sync.run")["outcome"] == "synced"
    assert client.rpc("notes.get", id=note["noteId"])["fields"]["Front"] == "edited on laptop"
    assert client.rpc("notes.get", id=added["noteId"])
    assert client.rpc("sync.run")["outcome"] == "synced"

    # A schema change (new field) needs a full sync; anki-cli never picks a side silently.
    client.rpc("noteTypes.editStructure", noteType={"name": "Basic"},
               edits=[{"op": "addField", "field": {"name": "Notes"}}])
    pending = client.rpc("sync.run")
    assert pending["outcome"] == "fullSyncRequired" and not pending["collectionComplete"]
    assert client.rpc("sync.run", mode="upload")["collectionComplete"]
    assert client.rpc("sync.run", profile="Laptop", mode="download")["collectionComplete"]
    fields = [f["name"] for f in client.rpc("noteTypes.get", profile="Laptop", noteType={"name": "Basic"})["fields"]]
    assert fields == ["Front", "Back", "Notes"]

    # The legacy action uses the stored login too.
    assert client.legacy("sync") is None
    client.rpc("sync.logout")
    assert client.legacy_error("sync") == "sync: auth not configured"


@pytest.mark.parametrize(("media", "error"), [
    ({"mediaComplete": False, "mediaError": "network down"}, "Media sync failed: network down"),
    ({"mediaComplete": False}, "Media sync did not finish in time."),
])
def test_legacy_sync_fails_when_media_sync_fails(client, monkeypatch, media, error):
    from ankicli.services.sync import Sync

    result = {"outcome": "synced", "fullSync": None, "serverMessage": "", "collectionComplete": True, **media}
    monkeypatch.setattr(Sync, "sync_run", lambda self, mode="auto", includeMedia=None: result)
    assert client.legacy_error("sync") == error


def test_legacy_sync_succeeds_without_media(client, monkeypatch):
    from ankicli.services.sync import Sync

    result = {"outcome": "synced", "fullSync": None, "serverMessage": "", "collectionComplete": True,
              "mediaComplete": True}
    monkeypatch.setattr(Sync, "sync_run", lambda self, mode="auto", includeMedia=None: result)
    assert client.legacy("sync") is None


class FakeAnkiWeb:
    """AnkiWeb hands every account its own server (sync12.ankiweb.net …) in the first reply
    and refuses full syncs and media syncs sent anywhere else. Anki's own sync server never
    does that, so the end-to-end test above can't catch a sync that ignores it."""

    SHARD = "https://sync12.ankiweb.example/"

    def __init__(self, monkeypatch, required: int = 3):
        from anki import sync_pb2
        from anki.collection import Collection

        self.full_syncs, self.media_syncs, self.status_checks = [], [], 0
        fake = self

        def sync_login(col, username, password, endpoint=None):
            return sync_pb2.SyncAuth(hkey="hkey", endpoint=endpoint or "")

        def sync_collection(col, auth, sync_media):
            assert not auth.endpoint, "the first request goes to AnkiWeb's main address"
            return sync_pb2.SyncCollectionResponse(required=required, new_endpoint=fake.SHARD, server_media_usn=7)

        def sync_status(col, auth):
            fake.status_checks += 1
            return sync_pb2.SyncStatusResponse(required=1, new_endpoint="" if auth.endpoint else fake.SHARD)

        def full_upload_or_download(col, *, auth, server_usn, upload):
            fake.full_syncs.append((auth.endpoint, upload))
            if auth.endpoint != fake.SHARD:  # what AnkiWeb's main address does
                raise Exception('HttpError { code: 400, context: "missing original size", source: None }')

        def sync_media(col, auth):
            fake.media_syncs.append(auth.endpoint)

        for name, fn in (("sync_login", sync_login), ("sync_collection", sync_collection),
                         ("sync_status", sync_status), ("full_upload_or_download", full_upload_or_download),
                         ("sync_media", sync_media)):
            monkeypatch.setattr(Collection, name, fn)
        monkeypatch.setattr(Collection, "media_sync_status", lambda col: sync_pb2.MediaSyncStatusResponse(active=False))


def test_first_ankiweb_sync_uses_the_accounts_own_server(client, monkeypatch):
    """A first sync after logging in to AnkiWeb downloads the collection (and media) from the
    server AnkiWeb assigned to the account, not from its main address."""
    web = FakeAnkiWeb(monkeypatch, required=3)  # 3 = full download
    client.rpc("sync.login", username="learner@example.com", password="pw")
    assert client.rpc("sync.account")["endpoint"] is None

    result = client.rpc("sync.run")
    assert result["outcome"] == "downloaded" and result["mediaComplete"]
    assert web.full_syncs == [(FakeAnkiWeb.SHARD, False)]
    assert web.media_syncs == [FakeAnkiWeb.SHARD]
    assert client.rpc("sync.account")["endpoint"] == FakeAnkiWeb.SHARD


def test_explicit_full_sync_right_after_login_finds_the_accounts_server(client, monkeypatch):
    """sync.run mode=download/upload skips the normal sync, so it asks where the account
    lives first instead of sending the full sync to AnkiWeb's main address."""
    web = FakeAnkiWeb(monkeypatch)
    client.rpc("sync.login", username="learner@example.com", password="pw")
    assert client.rpc("sync.run", mode="download")["outcome"] == "downloaded"
    assert web.full_syncs == [(FakeAnkiWeb.SHARD, False)]
    assert client.rpc("sync.account")["endpoint"] == FakeAnkiWeb.SHARD

    # Known now: no second question.
    assert client.rpc("sync.run", mode="upload")["outcome"] == "uploaded"
    assert web.full_syncs[-1] == (FakeAnkiWeb.SHARD, True) and web.status_checks == 1


def test_media_only_sync_right_after_login_finds_the_accounts_server(client, monkeypatch):
    web = FakeAnkiWeb(monkeypatch)
    client.rpc("sync.login", username="learner@example.com", password="pw")
    assert client.rpc("sync.media")["mediaComplete"] is True
    assert web.media_syncs == [FakeAnkiWeb.SHARD]


def test_self_hosted_servers_are_not_asked_where_the_account_lives(client, monkeypatch):
    web = FakeAnkiWeb(monkeypatch)
    client.rpc("sync.login", username="learner", password="pw", endpoint="http://192.168.1.5:8080/")
    client.rpc("sync.media")
    assert web.status_checks == 0 and web.media_syncs == ["http://192.168.1.5:8080/"]
