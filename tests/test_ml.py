import json
import logging

import pytest
import requests

from app.ml import MLClient, MLError, MLNotFound, TokenInvalid

TOKENS = 'http://tokens.test'


class Resp:
    def __init__(self, status, body=None):
        self.status_code = status
        self._body = body if body is not None else {}
        self.text = json.dumps(self._body)

    def json(self):
        return self._body


def tok(token, expira_em=9_999_999_999):
    return Resp(200, {'status': 'ok', 'token': token, 'user_id': 1, 'expira_em': expira_em})


class Session:
    """ML em `gets`; ml-tokens em `tokens` (GET /token/<nome>) e `pings` (POST /token/<nome>/ping)."""

    def __init__(self, gets, tokens=None, pings=None):
        self.gets = list(gets)
        self.tokens = list(tokens or [tok('velho')])
        self.pings = list(pings or [])
        self.get_headers = []
        self.token_calls = 0
        self.ping_calls = 0

    def get(self, url, headers=None, params=None, timeout=None):
        self.get_headers.append(headers['Authorization'])
        r = self.gets.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    def request(self, method, url, timeout=None):
        assert url.startswith(TOKENS + '/token/loja')
        if method == 'POST':
            assert url.endswith('/ping')
            self.ping_calls += 1
            r = self.pings.pop(0)
        else:
            self.token_calls += 1
            r = self.tokens.pop(0) if len(self.tokens) > 1 else self.tokens[0]
        if isinstance(r, Exception):
            raise r
        return r


def client(session):
    return MLClient(tokens_url=TOKENS, token_nome='loja', session=session, sleep=lambda s: None)


def test_ok_e_token_fica_em_memoria():
    s = Session([Resp(200, {'a': 1}), Resp(200, {'b': 2})])
    c = client(s)
    assert c.get('/x') == {'a': 1}
    assert c.get('/y') == {'b': 2}
    assert s.get_headers == ['Bearer velho', 'Bearer velho']
    assert s.token_calls == 1 and s.ping_calls == 0


def test_token_perto_de_vencer_busca_de_novo():
    s = Session([Resp(200), Resp(200)], tokens=[tok('velho', expira_em=0), tok('novo')])
    c = client(s)
    c.get('/x')
    c.get('/y')
    assert s.token_calls == 2


def test_401_pinga_uma_vez_e_usa_o_token_novo():
    s = Session([Resp(401), Resp(200, {'ok': True})], tokens=[tok('velho'), tok('novo')],
                pings=[Resp(200, {'status': 'ok', 'renovado': True})])
    assert client(s).get('/x') == {'ok': True}
    assert s.get_headers == ['Bearer velho', 'Bearer novo']
    assert s.ping_calls == 1


def test_401_persistente_nao_fica_em_loop():
    s = Session([Resp(401), Resp(401)], pings=[Resp(200, {'status': 'ok', 'renovado': False})])
    with pytest.raises(MLError) as exc:
        client(s).get('/x')
    assert exc.value.status == 401 and s.ping_calls == 1


def test_ping_503_vira_token_invalid():
    s = Session([Resp(401)], pings=[Resp(503, {'status': 'token_invalido'})])
    with pytest.raises(TokenInvalid):
        client(s).get('/x')


def test_get_token_503_vira_token_invalid():
    s = Session([], tokens=[Resp(503, {'status': 'token_invalido'})])
    with pytest.raises(TokenInvalid):
        client(s).get('/x')


def test_ml_tokens_fora_do_ar_nao_e_token_invalid():
    s = Session([], tokens=[requests.ConnectionError('recusado')])
    with pytest.raises(MLError) as exc:
        client(s).get('/x')
    assert not isinstance(exc.value, TokenInvalid)


def test_ping_502_nao_e_token_invalid():
    s = Session([Resp(401)], pings=[Resp(502, {'status': 'erro'})])
    with pytest.raises(MLError) as exc:
        client(s).get('/x')
    assert not isinstance(exc.value, TokenInvalid)


def test_404_nao_pinga():
    s = Session([Resp(404)])
    with pytest.raises(MLNotFound):
        client(s).get('/x')
    assert s.ping_calls == 0
    assert client(Session([Resp(404)])).get_or_none('/x') is None


def test_429_e_500_tentam_de_novo():
    s = Session([Resp(429), Resp(500), Resp(200, {'ok': 1})])
    assert client(s).get('/x') == {'ok': 1}


def test_desiste_apos_3_tentativas():
    s = Session([Resp(500), Resp(500), Resp(500)])
    with pytest.raises(MLError):
        client(s).get('/x')


def test_erro_de_rede_tenta_de_novo():
    s = Session([requests.ConnectionError('x'), Resp(200, {'ok': 1})])
    assert client(s).get('/x') == {'ok': 1}


def test_sem_configuracao():
    with pytest.raises(MLError):
        MLClient(tokens_url='', token_nome='', session=Session([])).get('/x')


def test_log_nao_mostra_token(caplog):
    s = Session([Resp(401), Resp(200, {})], tokens=[tok('APP_USR-SEGREDO-1'), tok('APP_USR-SEGREDO-2')],
                pings=[Resp(200, {'status': 'ok', 'renovado': True})])
    logger = logging.getLogger('ml-jrf')
    logger.propagate = True
    try:
        with caplog.at_level(logging.DEBUG, logger='ml-jrf'):
            client(s).get('/x')
    finally:
        logger.propagate = False
    assert 'SEGREDO' not in caplog.text
