import json

from app import config
from app.handlers import Outcome


def payload_for(title, content, method='POST'):
    info = config.INFOS['debug']
    return {
        'username': info['username'],
        'avatar_url': info['avatar_url'],
        'content': f"{info['role']} **{method} recebido!**",
        'embeds': [{'title': title, 'description': content, 'color': info['color']}],
    }


DEBUG_TAG = '🧪 **[DEBUG]**'


def mark_debug(payload):
    """Identifica no Discord um alerta reenviado com debug: true."""
    marked = dict(payload)
    content = marked.get('content')
    marked['content'] = f'{DEBUG_TAG} {content}' if content else DEBUG_TAG
    return marked


def handle(data, job, ml=None, now=None):
    """Notificação sem handler: manda o conteúdo bruto para o canal de debug."""
    body = json.dumps(data, ensure_ascii=False, indent=1)
    return Outcome(payload=payload_for('Conteúdo da Requisição:', body), channel='debug', note='sem handler')


def token_invalid_payload(error):
    info = config.INFOS['debug']
    steps = (
        f'O token `{config.ML_TOKEN_NOME}` do ml-tokens foi recusado pelo ML. Para reautorizar, no servidor:\n'
        f'`docker exec -it ml-tokens python -m scripts.autorizar {config.ML_TOKEN_NOME}`\n'
        f'e faça login na conta {config.CONTA} no link que ele mostrar.\n'
        'As notificações ficam guardadas na fila e saem sozinhas quando o token voltar.'
    )
    return {
        'username': info['username'],
        'avatar_url': info['avatar_url'],
        'content': f"{info['role']} **Token do Mercado Livre recusado: notificações pausadas**",
        'embeds': [{
            'title': 'Reautorize o app do ML',
            'description': f'{steps}\n\n```{error}```',
            'color': 0xfc0303,
        }],
    }


def token_ok_payload(minutes):
    info = config.INFOS['debug']
    return {
        'username': info['username'],
        'avatar_url': info['avatar_url'],
        'content': f'**Token do Mercado Livre voltou a funcionar** após {minutes:.0f} min. A fila foi retomada.',
    }


def failure_payload(job, error):
    info = config.INFOS['debug']
    return {
        'username': info['username'],
        'avatar_url': info['avatar_url'],
        'content': f"{info['role']} **Notificação falhou após todas as tentativas**",
        'embeds': [{
            'title': f"{job.get('topic')} — {job.get('dedup_key')}",
            'description': f'```{error}```',
            'color': info['color'],
            'fields': [{'name': 'Tentativas', 'value': str(job.get('attempts')), 'inline': True},
                       {'name': 'ID na fila', 'value': str(job.get('id')), 'inline': True}],
        }],
    }
