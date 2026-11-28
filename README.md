# Telegram → Obsidian Inbox

Bot pessoal do Telegram que transforma suas mensagens em notas `.md` numa pasta do seu PC (por exemplo, o inbox do seu vault do Obsidian).

Roda no próprio Windows com *long polling*: sem servidor, sem webhook e sem abrir porta no roteador.

## Funcionalidades

- **Uma nota por dia.** A primeira mensagem do dia cria `AAAA-MM-DD HHmm - primeiras palavras.md`. As seguintes entram no mesmo arquivo, separadas por `---` e pelo horário.
- **Frontmatter pronto para o Obsidian:**
  ```markdown
  ---
  criado: 2026-11-27T14:05
  origem: telegram
  tags: [inbox, ideia]
  ---
  Texto da mensagem, com **formatação** e quebras de linha preservadas
  ```
- **Tags:** `#ideia #projeto texto...` no início da mensagem → as tags vão para o frontmatter e saem do corpo.
- **Mensagens encaminhadas e links** também viram nota, com a origem no topo.
- **Mensagens pendentes:** o que você mandar com o PC desligado (o Telegram guarda até 24 h) é salvo quando o bot liga, com a data e hora do envio.
- **Comandos:** `/start` (status) e `/ultimas` (5 últimas notas salvas).
- **Fotos (opcional, desligado por padrão):** salvas em `anexos/` com o link na nota.
- **Resposta no chat:** `✅ Salvo: <arquivo>` ou o motivo do erro.

## Segurança

- **Token:** fica só no `.env`, que está no `.gitignore`. O log mascara o token.
- **Whitelist de chat ID:** qualquer outra pessoa, ou grupo, é ignorada em silêncio e registrada no `bot.log`.
- **Gravação:** só dentro da pasta de destino. O nome do arquivo é limpo e nenhum caminho é montado a partir do texto.
- **Conteúdo encaminhado de terceiros é desarmado** antes de entrar no vault:
  - blocos `dataviewjs`, `js-engine` etc. viram texto;
  - `$=` (Dataview) e `<% %>` (Templater) não rodam;
  - HTML (`<iframe>`, `<script>`) aparece como texto;
  - imagens remotas não são carregadas.
- **Uma instância por vez**, para evitar dois bots disputando as mensagens.

> Conversas com bots no Telegram **não** têm criptografia de ponta a ponta. Não mande senhas ou dados sensíveis por aqui.

## Instalação

Requisitos: Windows e Python 3.10+.

### 1. Criar o bot
1. No Telegram, abra o **@BotFather** → `/newbot` → escolha um nome e um usuário terminado em `bot`.
2. Guarde o token que ele mostra.
3. Recomendado: `/mybots` → seu bot → *Bot Settings* → *Allow Groups* → **Turn off**.

### 2. Instalar
```powershell
git clone <url-deste-repo>
cd <pasta-do-repo>
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
```
Edite o `.env`:

| Variável | O que é |
|---|---|
| `TELEGRAM_TOKEN` | token do @BotFather |
| `CHAT_IDS_PERMITIDOS` | seu chat ID (passo 3); vários separados por vírgula |
| `PASTA_DESTINO` | pasta onde as notas são gravadas (precisa existir) |
| `SALVAR_FOTOS` | `true` para salvar fotos em `anexos/` |

<details>
<summary>Sem Python no PC? Instale dentro da própria pasta do projeto</summary>

```powershell
winget install --id Python.Python.3.12 -e --scope user --override "/quiet InstallAllUsers=0 TargetDir=$PWD\python PrependPath=0 Include_launcher=0 Shortcuts=0"
.\python\python.exe -m venv .venv
```
A pasta `python/` já está no `.gitignore`.
</details>

### 3. Descobrir seu chat ID
1. Deixe `CHAT_IDS_PERMITIDOS` vazio e rode `.venv\Scripts\python bot.py`.
2. Mande `/start` para o seu bot. Ele não responde, mas grava no `bot.log` uma linha `ignorado: chat_id=123456789 ...`.
3. Coloque esse número em `CHAT_IDS_PERMITIDOS` e salve o `.env`. O bot relê o arquivo sozinho em até 60 s, ou você pode reiniciá-lo.

### 4. Testar
```powershell
.venv\Scripts\python -m unittest -v
```
No Telegram: `/start` deve responder 🟢. Mande um texto e confira o `✅ Salvo:` e o arquivo na pasta.

### 5. Iniciar com o Windows (segundo plano, sem janela)
```powershell
powershell -ExecutionPolicy Bypass -File .\iniciar_com_windows.ps1
```
Isso cria um atalho na pasta *Inicializar* que roda o bot com `pythonw`. Para remover, rode o mesmo comando com `-Remover`.

Para parar o bot que está rodando em segundo plano:
```powershell
Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object CommandLine -like '*bot.py*' | ForEach-Object { Stop-Process -Id $_.ProcessId }
```

## Problemas comuns

| Sintoma | Causa |
|---|---|
| Nada acontece ao mandar mensagem | Veja o `bot.log`. `TOKEN RECUSADO` = token errado ou revogado no `.env`. `ignorado: chat_id=...` = seu ID não está na whitelist. |
| Mandou para o bot errado | O chat ID é seu, não do bot. Confira se está conversando com o bot do token atual. |
| `já existe um bot rodando` | Já tem uma instância ativa (provavelmente a da inicialização). |

Se o token vazar, gere outro no @BotFather (*API Token* → *Revoke*) e cole no `.env`.

## Estrutura

| Arquivo | Função |
|---|---|
| `bot.py` | conexão com o Telegram, whitelist, comandos, log |
| `notes.py` | nome do arquivo, frontmatter, tags, formatação e gravação (sem dependência do Telegram) |
| `test_notes.py` | testes (`unittest`) |
| `iniciar_com_windows.ps1` | atalho de inicialização automática |
| `estado.json` *(gerado)* | qual é o arquivo de cada dia e as últimas notas |
| `bot.log` *(gerado)* | log com rotação (1 MB × 3) |
