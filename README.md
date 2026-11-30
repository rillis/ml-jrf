# ml-jrf

Recebe as notificações (webhooks) do Mercado Livre em `https://api1.rillis.com.br` (porta 52003, via cloudflared) e manda alertas para o Discord: vendas, mensagens, perguntas e reclamações.

## Como funciona

1. **web** (gunicorn, `app/web.py`): valida a notificação, grava o bruto em `posts`, enfileira em `webhook_queue` e responde **200 na hora**. Tópicos ignorados (`items`, `claims_actions`) também recebem 200, para o ML não reenviar. Se a fila estiver fora do ar, responde 503 e o ML reenvia.
2. **worker** (`app/worker.py`): pega os pendentes, consulta a API do ML, envia ao Discord e só então marca como `done`. Depois grava o histórico (`orders_v2`, `messages`, `questions`, `post_purchase`).
   - Falhou? Tenta de novo em 30s, 2min, 10min, 30min e 1h. Se todas falharem, o job vira `failed` e sai um aviso no webhook de debug.
   - Deduplicação: `dedup_key` UNIQUE (o `resource`). Pedidos, mensagens e perguntas alertam uma vez só. Reclamações voltam para a fila a cada notificação e só alertam quando o número de mensagens muda (`alert_key`).
3. Os dois processos rodam no mesmo container (`entrypoint.sh`). Se um morrer, o container sai e o Docker reinicia. Um vigia no `entrypoint.sh` também derruba o container se o worker ficar mais de 10 min sem heartbeat (`WATCHDOG_MAX_AGE`), porque o Docker não reinicia container só por estar `unhealthy`.
4. `GET /imgs/<nome>.png` serve os avatares e ícones dos alertas (arquivos em `app/imgs`), que o Discord busca em `https://api1.rillis.com.br/imgs/`. Para trocar uma imagem, substitua o arquivo e faça o rebuild.
5. `GET /health` mostra a fila (pendentes, falhas, atrasados), o heartbeat do worker e se o token está OK. Fica `503` se o banco cair, o worker parar, a fila atrasar mais de 5 min ou o token for recusado.

## Token do ML

O token vem do [ml-tokens](https://github.com/rillis/ml-tokens) (`ML_TOKENS_URL` e `ML_TOKEN_NOME` no `.env`): o ml-jrf pede o token pela API e, se o ML responder 401, chama o ping do ml-tokens e busca o token de novo. O ml-jrf nunca renova o token.

Se o ml-tokens disser que o token foi recusado (`503`), a fila **pausa**: as notificações ficam guardadas, sem gastar tentativas. Sai **um** aviso no canal de debug com o comando para reautorizar no ml-tokens, e outro quando voltar. O worker retoma sozinho em até 5 min depois da reautorização.

## Deploy

```bash
cp .env.example .env   # e preencha
mkdir -p data logs
docker compose run --rm ml-jrf python -m scripts.migrate     # cria a tabela (idempotente)
docker compose up -d --build
docker logs -f ml-jrf
```

O código vai dentro da imagem: depois de qualquer alteração, rode `docker compose up -d --build`. Só `data/` e `logs/` (security.log, com rotação de 5 MB x 3) são montados.

## Testes

```bash
docker run --rm -u 1000 -v "$PWD":/src -w /src ml-jrf:latest sh -c "pip install -q --user -r requirements-dev.txt && python -m pytest -q -p no:cacheprovider"
```

As fixtures em `tests/fixtures` são respostas reais da API do ML, recortadas e anonimizadas.

## Consultas úteis

```sql
SELECT status, COUNT(*) FROM webhook_queue GROUP BY status;
SELECT id, topic, dedup_key, attempts, last_error FROM webhook_queue WHERE status IN ('failed','pending') ORDER BY id DESC;
-- reprocessar um job que falhou
UPDATE webhook_queue SET status='pending', attempts=0, next_attempt_at=NOW() WHERE id=<id>;
```

## Ensaio

Com `ENSAIO=1`, a instância usa a tabela `webhook_queue_ensaio`, não grava `posts` nem histórico e não menciona cargos. Use apontando `DISCORD_WEBHOOK_URL` para o webhook de debug. Para reenviar notificações reais: `python -m scripts.replay --url http://127.0.0.1:8000/`.
