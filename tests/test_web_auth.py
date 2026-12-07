import pytest
from fastapi.testclient import TestClient

import web.app as webapp
import web.banco as banco


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(banco, "DB_PATH", tmp_path / "teste.db")
    with TestClient(webapp.app) as test_client:
        yield test_client


def criar_admin(client):
    resposta = client.post("/api/auth/setup", json={"username": "admin", "display_name": "Admin", "password": "senha-forte"})
    assert resposta.status_code == 200


def entrar(client, usuario, senha):
    return client.post("/api/auth/login", json={"username": usuario, "password": senha})


def test_primeiro_acesso_pede_admin(client):
    assert client.get("/api/auth/status").json() == {"configured": False, "user": None}


def test_admin_so_pode_ser_criado_uma_vez(client):
    criar_admin(client)
    resposta = client.post("/api/auth/setup", json={"username": "outro", "display_name": "Outro", "password": "senha-forte"})
    assert resposta.status_code == 409


def test_login_e_logout(client):
    criar_admin(client)
    assert entrar(client, "admin", "errada").status_code == 401
    assert entrar(client, "ADMIN", "senha-forte").json()["user"]["role"] == "admin"
    assert client.get("/api/auth/status").json()["user"]["username"] == "admin"
    client.post("/api/auth/logout")
    assert client.get("/api/auth/status").json()["user"] is None


def test_admin_gerencia_operadores(client):
    criar_admin(client)
    entrar(client, "admin", "senha-forte")
    novo = {"username": "maria", "display_name": "Maria", "password": "senha-maria"}
    assert client.post("/api/admin/users", json=novo).status_code == 201
    assert client.post("/api/admin/users", json=novo).status_code == 409
    assert client.delete("/api/admin/users/admin").status_code == 403

    entrar(client, "maria", "senha-maria")
    assert client.get("/api/admin/users").status_code == 403

    entrar(client, "admin", "senha-forte")
    assert client.delete("/api/admin/users/maria").status_code == 200
    assert entrar(client, "maria", "senha-maria").status_code == 401


def test_rotas_exigem_login(client):
    assert client.get("/api/admin/users").status_code == 401


def test_validacao_de_conta(client):
    resposta = client.post("/api/auth/setup", json={"username": "ab", "display_name": "A", "password": "senha-forte"})
    assert resposta.status_code == 400
    resposta = client.post("/api/auth/setup", json={"username": "admin", "display_name": "A", "password": "curta"})
    assert resposta.status_code == 400
