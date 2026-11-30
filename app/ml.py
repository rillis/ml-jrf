"""Cliente da API do Mercado Livre. O token vem do ml-tokens; este serviço nunca renova token."""
import threading
import time

import requests

from app import config, log

_logger = log.get('ml')


class MLError(Exception):
    def __init__(self, status, url, body=''):
        super().__init__(f'ML {status} em {url}: {str(body)[:300]}')
        self.status = status
        self.url = url


class MLNotFound(MLError):
    pass


class TokenInvalid(MLError):
    """O ML recusou o refresh token (o ml-tokens respondeu 503): só volta reautorizando no ml-tokens."""


class MLClient:
    MAX_ATTEMPTS = 3

    def __init__(self, tokens_url=None, token_nome=None, session=None, sleep=time.sleep):
        self.tokens_url = (tokens_url if tokens_url is not None else config.ML_TOKENS_URL).rstrip('/')
        self.token_nome = token_nome if token_nome is not None else config.ML_TOKEN_NOME
        self.session = session or requests.Session()
        self._sleep = sleep
        self._tok = None
        self._lock = threading.Lock()

    def _url(self, path):
        return path if path.startswith('http') else config.ML_API_URL + path

    def _tokens(self, metodo, caminho=''):
        url = f'{self.tokens_url}/token/{self.token_nome}{caminho}'
        if not self.tokens_url or not self.token_nome:
            raise MLError('config', 'ml-tokens', 'ML_TOKENS_URL e ML_TOKEN_NOME não configurados')
        try:
            resp = self.session.request(metodo, url, timeout=30)
        except requests.RequestException as err:
            raise MLError('rede', url, err) from err
        if resp.status_code == 503:
            raise TokenInvalid(503, url, resp.text)
        if resp.status_code != 200:
            raise MLError(resp.status_code, url, resp.text)
        return resp.json()

    def token(self, novo=False):
        """Token em memória; busca de novo no ml-tokens quando pedido ou perto de vencer."""
        with self._lock:
            t = self._tok
            if novo or not t or t.get('expira_em', 0) - 60 < time.time():
                t = self._tok = self._tokens('GET')
            return t['token']

    def ping(self):
        """Depois de um 401: o ml-tokens confere o token e renova se precisar."""
        js = self._tokens('POST', '/ping')
        self.token(novo=True)
        return js

    def get(self, path, params=None):
        url = self._url(path)
        refreshed = False
        attempt = 0
        while True:
            attempt += 1
            token = self.token()
            try:
                resp = self.session.get(url, headers={'Authorization': 'Bearer ' + token}, params=params, timeout=10)
            except requests.RequestException as err:
                if attempt >= self.MAX_ATTEMPTS:
                    raise MLError('rede', url, err) from err
                _logger.warning(f'GET {url} falhou ({err}), tentativa {attempt}/{self.MAX_ATTEMPTS}')
                self._sleep(attempt)
                continue

            status = resp.status_code
            if status < 400:
                _logger.debug(f'GET (ML) OK: {url}')
                try:
                    return resp.json()
                except ValueError:
                    return resp.text

            if status == 401 and not refreshed:
                _logger.warning(f'GET {url}: 401, pedindo ao ml-tokens para conferir o token')
                self.ping()
                refreshed = True
                attempt -= 1  # o ping não conta como tentativa
                continue

            if (status == 429 or status >= 500) and attempt < self.MAX_ATTEMPTS:
                wait = attempt * 2
                _logger.warning(f'GET {url}: {status}, nova tentativa em {wait}s ({attempt}/{self.MAX_ATTEMPTS})')
                self._sleep(wait)
                continue

            if status == 404:
                raise MLNotFound(status, url, resp.text)
            raise MLError(status, url, resp.text)

    def get_or_none(self, path, params=None):
        """Para dados opcionais: 404 vira None em vez de exceção."""
        try:
            return self.get(path, params=params)
        except MLNotFound:
            return None
