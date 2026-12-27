import pytest
from fastapi.testclient import TestClient

TOKEN = "test-token-0123456789"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """Каждый тест — в своей временной папке данных, реальная папка пользователя не трогается."""
    monkeypatch.setenv("STORYSTUDIO_HOME", str(tmp_path / "home"))
    from storystudio import models
    monkeypatch.setattr(models, "ensure", lambda: True)  # тесты не качают модели параллакса
    return tmp_path / "home"


@pytest.fixture
def fake_keyring(monkeypatch):
    store: dict[tuple[str, str], str] = {}
    import keyring

    monkeypatch.setattr(keyring, "set_password", lambda s, n, v: store.__setitem__((s, n), v))
    monkeypatch.setattr(keyring, "get_password", lambda s, n: store.get((s, n)))

    def _del(s, n):
        from keyring.errors import PasswordDeleteError

        if (s, n) not in store:
            raise PasswordDeleteError(n)
        del store[(s, n)]

    monkeypatch.setattr(keyring, "delete_password", _del)
    return store


@pytest.fixture
def client(home, fake_keyring):
    from storystudio.api import create_app

    app = create_app(TOKEN, start_worker=False)
    with TestClient(app, headers={"X-Studio-Token": TOKEN}) as c:
        yield c
