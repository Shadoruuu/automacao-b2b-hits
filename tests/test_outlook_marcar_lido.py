"""OutlookClassicReader.marcar_como_lido com COM falso (sem Outlook)."""
from __future__ import annotations

import pytest

from integrations.outlook.outlook_classic import OutlookClassicError, OutlookClassicReader


class ItemFalso:
    def __init__(self, classe=43, nao_lido=True):
        self.Class = classe
        self.UnRead = nao_lido
        self.salvo = False

    def Save(self):
        self.salvo = True


class SessaoFalsa:
    def __init__(self, item):
        self.item = item
        self.pedidos = []

    def GetItemFromID(self, entry_id, store_id):
        self.pedidos.append((entry_id, store_id))
        return self.item


class LojaFalsa:
    StoreID = "STORE"


def leitor(item):
    r = object.__new__(OutlookClassicReader)
    r._session = SessaoFalsa(item)
    r._store = lambda: LojaFalsa()
    return r


def test_marca_nao_lido_e_salva():
    item = ItemFalso()
    r = leitor(item)
    assert r.marcar_como_lido("ID1") is True
    assert item.UnRead is False and item.salvo
    assert r._session.pedidos == [("ID1", "STORE")]


def test_ja_lido_nao_salva():
    item = ItemFalso(nao_lido=False)
    assert leitor(item).marcar_como_lido("ID1") is False
    assert not item.salvo


def test_item_que_nao_e_email_e_recusado():
    item = ItemFalso(classe=26)
    with pytest.raises(OutlookClassicError):
        leitor(item).marcar_como_lido("ID1")
    assert item.UnRead is True
