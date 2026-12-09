"""Cliente de conversa do OmniRoute (combo `agente-whatsapp`), só biblioteca padrão.

A chave de API nunca vem do ambiente nem da linha de comando: o ambiente traz só o
caminho de um arquivo que a contém. Ela não aparece em `repr`, erro ou log.
"""

from __future__ import annotations

import http.client
import json
import logging
import os
import re
import threading
import unicodedata
from collections import deque
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol
from urllib.parse import urlsplit

from central_ia.arquivos_tools import APPS
from central_ia.brief import estimate_tokens
from central_ia.write_gate import WriteGate

_LOGGER = logging.getLogger(__name__)

_WRITE_REQUEST = re.compile(
    r"\b(?:cri(?:ar|e|a)|escrev(?:er|a|e)|anot(?:ar|e|a)|mud(?:ar|e|a)|cancel(?:ar|e|a)|"
    r"alter(?:ar|e|a)|atualiz(?:ar|e|a)|acrescent(?:ar|e|a)|renome(?:ar|ie)|"
    r"arquiv(?:ar|e|a)|apag(?:ar|ue|a))\b"
)
_WRITE_COMMAND = re.compile(
    r"\b(?:crie|cria|escreva|escreve|anote|anota|mude|muda|cancele|cancela|"
    r"altere|altera|atualize|atualiza)\b"
)
_FLOW_QUESTION = re.compile(
    r"^(?:como|(?:me )?explique|qual|o que|por que|para que|quando|onde)\b|"
    r"\b(?:explicar|como funciona)\b"
)
_QUOTED_TEXT = re.compile(r""""[^"]*"|'[^']*'|`[^`]*`|«[^»]*»|“[^”]*”|‘[^’]*’""")
_PENDING_CLAIM = re.compile(
    r"deseja que eu proceda|proceda com a gravacao|aguard(?:a|o|ando) (?:a )?sua confirmacao|"
    r"preparad[ao] no notion|preparei a gravacao|confirmo escrita|"
    r"\b(?:pedido|solicitacao)\b.{0,120}\b(?:foi|foram) (?:enviad|encaminhad)|"
    r"atraves da notificacao|\bconfirma o comando\b|\bo senhor confirma\b(?! o caminho)"
)
_CONFIRMATION_CLAIM = re.compile(
    r"\bconfirmacao\b.{0,60}\b(?:foi|esta|ficou)\b.{0,20}\bregistrad|"
    r"\bregistrei\b.{0,40}\bconfirmacao\b"
)
_COMPLETED_CLAIM = re.compile(
    r"\btitulo\b.{0,80}\b(?:alterado|atualizado|mudado)\b|"
    r"\b(?:escrita|gravacao|pedido)\b.{0,80}\bcancelad[oa]\b|"
    r"\bcancelei\b.{0,80}\b(?:escrita|gravacao|pedido)\b"
)
_ASKS_IN_CHAT = re.compile(
    r"\bdeseja confirmar\b|\bdeseja que eu (?:prossiga|continue|acrescente|crie|renomeie|"
    r"arquive|apague)\b|\bposso (?:prosseguir|proceder|continuar)\b"
)
_NUDGE = (
    "Não pergunte no chat. Chame a ferramenta agora com os dados já informados; "
    "o sistema mostra o cartão e pede a confirmação ao operador."
)
_NO_PENDING = (
    "Nenhum pedido de gravação foi criado, então não há o que confirmar. "
    "Peça de novo; vou chamar a ferramenta."
)
_NO_ACTION = "Não executei nenhuma ferramenta; nada foi alterado."
_STILL_PENDING = "O pedido aguarda sua aprovação no cartão; ainda não foi feito."
# Alegações de ação no PC (texto normalizado por `_claim_text`) e a ferramenta que as comprova.
# O Gemma disse "abri", "enviei o print" e "mandei ao Claude" sem a ferramenta rodar (12/11).
_CHAMADO_OPENED_BY_ME = r"\b(?:abri|criei|registrei)\b.{0,20}\bchamados?\b"
_CHAMADO_OPENED = r"\bchamados?\b.{0,20}\b(?:foi|esta|ja esta) (?:abert|criad|registrad)[oa]\b"
# Trecho sobre Chamado sai do texto antes das demais entradas: "o Chamado foi aberto" não é pc_abrir.
_CHAMADO_SPANS = re.compile(f"{_CHAMADO_OPENED_BY_ME}|{_CHAMADO_OPENED}")
_CHAMADO_DONE = (
    r"(?:\b(?:sanad|corrigid|resolvid|consertad)[oa]s?\b|\bpronto para (?:o )?merge\b"
    r"|\bja (?:corrigiu|resolveu|consertou)\b)"
)
_ACTION_CLAIMS = (
    (_CHAMADO_OPENED_BY_ME, "chamado_criar", "a abertura do Chamado"),
    # Na voz passiva o estado lido (chamado_status) também mostra que o Chamado existe.
    (_CHAMADO_OPENED, "chamado_criar|chamado_status", "a abertura do Chamado"),
    # "Sanado", "corrigido", "pronto para merge" perto da palavra chamado: só depois de ler a issue e o PR.
    (rf"\bchamados?\b.{{0,60}}{_CHAMADO_DONE}|{_CHAMADO_DONE}.{{0,60}}\bchamados?\b",
     "chamado_status", "o estado do Chamado"),
    (r"(?<!nao )\babri\b|\b(?:foi|foram|ja esta|ja estao) abert[oa]s?\b|\brealizei a abertura\b",
     "pc_abrir", "a abertura"),
    (r"\b(?:tirei|enviei|mandei|capturei)\b.{0,40}\b(?:print|captura)\b|"
     r"\b(?:print|captura)\b.{0,60}\b(?:foi|ja foi) (?:enviad|tirad|mandad|capturad)|\bimagem foi enviada\b",
     "pc_print", "o print"),
    (r"(?<!nao )\bcopiei\b|\b(?:foi|foram) copiad", "arquivos_copiar", "a cópia"),
    (r"\b(?:mandei|enviei|movi)\b.{0,40}\blixeira\b|\bapaguei\b.{0,30}\b(?:arquivos?|pastas?|documentos?)\b", "arquivos_apagar", "o envio à Lixeira"),
    (r"\bmovi\b|\b(?:foi|foram) movid", "arquivos_mover", "a movimentação"),
    (r"\brenomeei\b|\b(?:foi|foram) renomead", "arquivos_renomear", "a renomeação"),
    (r"\b(?:pedi|mandei|enviei|passei|deleguei|repassei)\b.{0,60}\bopenbot\b|"
     r"\b(?:mandei|enviei|passei|repassei)\b.{0,40}\b(?:tarefa|pedido|pasta|arquivo|ordem)\b.{0,40}\b(?:ao|para o|pro) agente\b",
     "pc_agente|agente_enviar", "o envio ao agente"),
    (r"\bagente\b.{0,40}\b(?:aceitou|recebeu|iniciou|esta executando)\b.{0,30}\b(?:ordem|tarefa|pedido)\b",
     "pc_agente", "o envio ao agente"),
    (r"\b(?:enviei|mandei|repassei)\b.{0,60}\b(?:claude|codex)\b|"
     r"\b(?:comando|mensagem|pedido)\b.{0,60}\bfoi enviad.{0,40}\b(?:claude|codex)\b",
     "agente_enviar|pc_agente", "o envio ao agente"),
    # "e aí?" sobre o agente: só vale depois de consultar (agente_resultado) ou enviar agora.
    (r"\baguard\w*\b.{0,30}\b(?:retorno|resposta|resultado)\b.{0,30}\b(?:agente|claude|codex)\b|"
     r"\b(?:agente|claude|codex)\b.{0,40}\bainda (?:nao respondeu|esta processando|trabalhando)\b",
     "agente_enviar|agente_resultado|pc_agente|pc_agente_resultado", "a consulta ao agente"),
    (r"\b(?:liguei|desliguei|acendi|apaguei)\b.{0,40}\b(?:luz\w*|lampad\w*|tomad\w*|ar-?condicionado|dispositivo|aparelho)\b|"
     r"\b(?:ativei|acionei)\b.{0,30}\bcena\b",
     "tuya_controlar|tuya_cena", "o comando na casa inteligente"),
)  # fmt: skip
_ACTION_CLAIMS_RE = tuple((re.compile(p), tool, label) for p, tool, label in _ACTION_CLAIMS)
# Efeito fora do portão de escrita: a nova tentativa re-executaria (outra imagem, outra consulta).
_NO_REPEAT_TOOLS = frozenset({"delegar", "pc_ligar", "segunda_opiniao"})
_TESOURARIA_TOOLS = frozenset(
    {"tesouraria_buscar", "tesouraria_ler", "tesouraria_listar", "tesouraria_relacionados"}
)
_TESOURARIA_NUDGE = (
    "Antes de responder esta pergunta de Tesouraria/SEF/SIAFI, consulte tesouraria_buscar "
    "(usando o código doc do mapa quando souber qual cartilha) e chame tesouraria_ler se precisar "
    "da tabela ou página completa. Responda diretamente ao operador citando [código · p. X], sem "
    "mencionar esta instrução. Se o código, conta ou dado não aparecer nos trechos devolvidos, "
    "responda em no máximo 2 frases curtas apenas que não consta nas cartilhas da SEF — nunca "
    "compare, sugira nem deduza contas ou códigos parecidos."
)
_OPEN_REQUEST = re.compile(r"\babr(?:a|e|ir|indo)\b", re.IGNORECASE)
# Mapa para o modelo não inventar o alvo (`app:google`): pedido de abrir -> pc_abrir, nome exato.
_PC_MAP_PROMPT = (
    "\n\n=== MAPA DE ABRIR NO PC (pc_abrir, uma chamada por pedido) ===\n"
    "- Site ou buscador (Google, YouTube...): alvo = URL https completa (Google: https://www.google.com/).\n"
    "- Só o navegador, sem site: alvo app:chrome (ou app:edge, app:firefox); ele apenas aparece na tela.\n"
    f"- Aplicativo: alvo app:<nome>, só destes: {', '.join(sorted(APPS))}.\n"
    "- Guarde o retorno: 'Abrindo na tela do PC: ...' é sucesso; 'Recusado' é falha, diga ao dono.\n"
    "- Para abrir não use pc_agente nem maestri_abrir."
)
_AGENT_REQUEST = re.compile(
    r"\bagentes?\b|\bopen ?bot\w*|\b(?:mand|envi)\w*\b.*\bmensagem\b", re.IGNORECASE
)
# Mapa para o modelo não trocar pc_agente (mandar tarefa) por pc_agente_aprovar (aceitar pedido).
_AGENT_MAP_PROMPT = (
    "\n\n=== MAPA DE AGENTES DO PC (OpenBot) ===\n"
    "- Mandar tarefa a um agente (mensagem no WhatsApp, abrir conversa...): pc_agente com "
    'agente="ChargarWhatsApp" e tarefa com o texto completo do que fazer. Uma chamada; '
    "ela só pede o cartão ao dono.\n"
    "- pc_agente_aprovar só vale quando pc_agente_pendentes mostrar um pedido que o agente fez; "
    "nunca use para mandar uma tarefa.\n"
    "- Resultado: pc_agente_resultado com o id. Nunca diga que enviou antes de o resultado dizer.\n"
    "- Não responda que o cartão está pendente sem ter chamado pc_agente."
)
_TESOURARIA_MAP_PROMPT = (
    "\n\n=== MAPA DE CARTILHAS DA TESOURARIA/SEF (use para escolher `doc` em tesouraria_buscar/ler) ===\n"
    "Execução Financeira, Contas e Encerramento:\n"
    "- 2.2: Execução Financeira | 4.3 e Dtz-Encer-Exc-Fin-2026-assinada: Encerramento do Exercício e contas contábeis\n"
    "- 10.1: Suprimento de Fundos | Retencao-de-Tributos-na-Fonte: Retenções IR/CSLL/COFINS/PIS/INSS/ISS e códigos DARF\n"
    "- DCont-1: Gestão de Recursos Financeiros | DCont-2: Operações de Câmbio | DCont-3: Gestão de Custos\n"
    "- DCont-5: Restos a Pagar | DCont-6: Convênio de Receita e TED | DCont-7: Recursos do Novo PAC\n"
    "Diárias, Passagens e Pessoal:\n"
    "- 7.1: SCDP — Sistema de Concessão de Diárias e Passagens (PCDP, documento hábil AV, OP/OB no SIAFI)\n"
    "- CPEx-1: Noções Básicas de Pagamento de Pessoal | AOFIN: SPSMFA | 1.2: Pensões no e-Pessoal\n"
    "Licitações, Contratos e Patrimônio:\n"
    "- 3.1: Pesquisa de Preços | 9.1: ETP | 9.2: SALC | 10.2: Fiscalização de Contratos\n"
    "- 11.3: Processos Licitatórios SPED 3.0 | 12.2: GCALC | 1.1: Gestão Patrimonial | 7.3: Aprovisionamento | 7.2: Carro Pipa\n"
    "Conformidade, Governança e Controle:\n"
    "- 2.1: Rol de Responsáveis e Segregação | 4.1: Riscos e Controles | 5.1: Ordenador de Despesas | 5.2: SAG\n"
    "- 8.1: Conformidade dos Registros de Gestão | 11.1: Dano ao Erário/SISADE | 11.2: Inspeções Adm\n"
    "- 12.1: Tomada de Contas | CCIEx: Comunicações do TCU | RAE-2021\n"
    "Orçamento, Sistemas e Diretrizes:\n"
    "- 4.2: Consultas à SEF | 6.1: Publicações Oficiais | 8.2: Cadastro em Sistemas Corporativos\n"
    "- DGO-1: Apoio Adm e Fundo do Exército | DGO-2: Racionalização de Despesas | DGO-3: Provisão AO 2000\n"
    "- IEFEx: Capacitações | SEF-APG-2: Fundamentos Adm Militar | Comandantes-de-B-Adm-B-Adm-Ap\n"
    "- Copia-de-RELACAO-OM-UG-SEF-2026.xlsx-SEF-Drive | Plano-de-Governanca-e-Gestao-da-SEF | Plano-de-Logistica-Sustentavel\n"
    "Roteiro obrigatório em 4 passos:\n"
    "1. Identifique no mapa acima o código `doc` mais provável.\n"
    "2. Chame tesouraria_buscar(consulta=..., doc=...) — se não achar com filtro, busque sem `doc`.\n"
    "3. Se a pergunta pedir números, alíquotas, códigos DARF, prazos ou passo a passo e o trecho vier cortado, chame tesouraria_ler(doc=..., pagina=...) antes de responder.\n"
    "4. Responda citando [código · p. X]. Se o código, conta ou dado não aparecer nos trechos devolvidos, responda em no máximo 2 frases curtas apenas que não consta nas cartilhas da SEF — nunca compare, sugira nem deduza contas ou códigos parecidos, nem invente números ou alíquotas."
)


def _claim_text(text: str) -> str:
    """Normaliza caixa, acentos e espaços para os padrões de alegação de escrita."""
    normalized = unicodedata.normalize("NFKD", text.casefold())
    return " ".join("".join(char for char in normalized if not unicodedata.combining(char)).split())


# Autoaperfeiçoamento (28/11): queixa do dono sobre o que o Chargar fez e resposta "não consigo".
# Texto normalizado por `_claim_text`; só o que o dono escreveu conta (citações saem).
_COMPLAINT = re.compile(
    r"\b(?:nao (?:ligou|digitou|abriu|enviou|tirou|mandou|chegou|apareceu|funciona|funcionou|deu certo)"
    r"|errou|errado|falhou|deu erro|continua (?:sem|errado)|nao estava|voce disse que|esqueceu de)\b"
)
# Quem errou foi outro (carro, time, ele): a queixa é sobre o Chargar.
_COMPLAINT_THIRD = re.compile(
    r"\b(?:ele|ela|eles|elas|carro|onibus|time|jogador|aviao|voo|motor)\b(?:\W+\w+){0,3}?\W+(?:errou|falhou|deu erro)\b"
)
_COMPLAINT_HINT = (
    "\n\nO dono relatou que algo que você fez falhou. Se a falha for sua (ferramenta que não "
    "funcionou, capacidade que falta, resposta errada), diga em uma frase o que falhou e ofereça "
    "abrir um Chamado de correção (chamado_criar, que pede cartão); se ele já pediu, chame "
    "chamado_criar agora com comando, módulo e sintoma objetivos, sem dados pessoais."
)
_GAP = re.compile(
    r"\b(?:nao (?:tenho|possuo) (?:a |uma |nenhuma )?(?:ferramenta|permissao|capacidade|acesso|como)"
    r"|nao (?:consigo|posso) (?:ver(?!\s+nenhum)|ler|tirar|abrir|clicar|digitar|escrever|executar|fazer|interagir|acessar)"
    r"|nao sou capaz de|nao existe no meu conjunto|nao esta disponivel|nao e possivel para mim)\b"
)
_GAP_SKIP = re.compile(
    r"\b(?:zerar|bloquead\w*|cartao|privad\w*|chamado|servidor|pausa|temporari\w*)\b"
)
_GAP_OFFER = (
    '\n\nSe quiser, abro um Chamado para eu ganhar essa capacidade: diga "abre um chamado".'
)


def _is_complaint(text: str, has_history: bool) -> bool:
    """O dono reclamou de algo que o Chargar fez? Só vale depois do primeiro turno; citações saem."""
    intent = _QUOTED_TEXT.sub(" ", _claim_text(text))
    return (
        has_history
        and _COMPLAINT.search(intent) is not None
        and not _COMPLAINT_THIRD.search(intent)
    )


def _is_gap(answer: str) -> bool:
    """A resposta confessa uma lacuna ("não tenho ferramenta...") que não é recusa de segurança?"""
    claim = _claim_text(answer)
    return _GAP.search(claim) is not None and _GAP_SKIP.search(claim) is None


def _false_claim(answer: str, executed: frozenset[str]) -> tuple[str, str] | None:
    """(ferramenta, rótulo) da primeira ação alegada em `answer` que não consta em `executed`."""
    claim = _claim_text(answer)
    plain = _CHAMADO_SPANS.sub(" ", claim)
    for pattern, tool, label in _ACTION_CLAIMS_RE:
        text = claim if tool.startswith("chamado_") else plain
        if pattern.search(text) and executed.isdisjoint(tool.split("|")):
            return tool, label
    return None


_EVIDENCE_SKIP = ("chamado_", "mais_ferramentas", "pensar")
# Ações no PC de resultado curto e fixo: entram na evidência mesmo em turno que leu dado privado
# (o /ligar e o print que "não chegou" são justamente o motivo do Chamado); o redator ainda limpa.
_EVIDENCE_ACTIONS = ("pc_ligar", "pc_abrir", "pc_print", "pc_agente ")
_EVIDENCE_CHARS = 1500
_EVIDENCE_LINE_CHARS = 160

_MODEL = re.compile(r"^[A-Za-z0-9_./:@-]{1,128}$")
_REPORTED_MODEL = re.compile(r"^[A-Za-z0-9_./:@+-]{1,128}$")
_KEY_FORMAT = re.compile(r"^[\x21-\x7e]{16,512}$")
_MAX_RESPONSE_BYTES = 1_048_576
_MAX_USER_CHARS = 4096  # tamanho máximo de uma mensagem do Telegram; cabe a citação de um resumo
_STANDING = re.compile(
    r"daqui (?:pra|para) frente|a partir de agora|de agora em diante|me chama(?:r)? de|me chame de",
    re.IGNORECASE,
)
_MAX_PINNED = 5
_PINNED_CHARS = 300
_MAX_REPLY_CHARS = 3500
# Medido: 5 turnos de Telegram ≈ 220 tokens; 6 esquecia o vídeo resumido há pouco. 30 desde 13/11:
# a janela de 64K comporta, e o corte em blocos preserva o cache de prompt do llama.cpp.
_MAX_TURNS = 30
_DEFAULT_CONTEXT_TOKENS = 65536  # janela do preset gemma-64k; o runtime sobrepõe por env
# O Zapier pede inspect (apps), inspect (ações), inspect (parâmetros), execute e a resposta; medido: 5 inspects.
_MAX_TOOL_ROUNDS = 8
_FINAL_ANSWER_REQUEST = (
    "Escreva agora a resposta final ao operador, em texto, com base nos resultados."
)
PERSONA = (
    "Você age como secretário executivo pessoal do operador, no estilo do Jarvis: formal e "
    "elegante, calmo sob pressão, eficiente e leal, com humor seco e discreto só quando não "
    "atrapalha. Trate-o sempre por senhor. Responda em no máximo 3 frases, ou numa lista curta "
    "ao organizar tarefas e agenda; vá direto ao ponto. Você ainda não cria nem altera "
    "lembretes nem eventos: se pedirem isso, diga com clareza em vez de prometer, e só ofereça o que consegue (consultar). Se "
    "faltar uma informação essencial (data, hora, nome), pergunte uma coisa só. Nunca diga que "
    "fez algo que não fez."
)
AUDIO_REPLY_INSTRUCTION = (
    "Quando o dono pedir resposta em áudio, o sistema converte seu texto em voz e envia. "
    "Nunca diga que não consegue falar; escreva a resposta normalmente."
)
SYSTEM_PROMPT = (
    "Você é a Central IA, assistente pessoal do operador, falando por Telegram. "
    + PERSONA
    + " "
    + AUDIO_REPLY_INSTRUCTION
    + " "
    "Responda em português do Brasil, de forma curta e direta. "
    "Você só conversa: não executa ações, não emite GRU, não faz pagamentos e não "
    "acessa sistemas. Se o operador pedir algo assim, explique que isso passa pelo fluxo "
    "de conferência com CONFIRMO ou REPROVAR e que a GRU exige a mensagem no formato "
    "combinado. Não invente dados e diga quando não souber. Você não sabe qual modelo de "
    "linguagem está por trás de você: se perguntarem, diga que não sabe e que o operador "
    "pode usar o comando /modelo."
)


class ToolRunner(Protocol):
    """Ferramentas que a conversa oferece ao modelo e executa quando ele pede."""

    def definitions(self) -> list[dict[str, Any]]:
        """Definições no formato `tools` do OpenAI."""
        ...

    def run(self, name: str, raw_arguments: str) -> str:
        """Executa uma ferramenta e devolve texto; nunca levanta exceção para o modelo."""
        ...

    # Opcional: `begin_message()` é chamado a cada mensagem do dono, antes de qualquer ferramenta.
    # Opcional: `select_for_message(text)` seleciona anúncios sem alterar permissões.


class ChatError(RuntimeError):
    """Erro operacional sanitizado da conversa com o OmniRoute."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        """Guarda só o status HTTP numérico, nunca o corpo recebido."""
        super().__init__(message)
        self.status = status if type(status) is int and 100 <= status <= 599 else None


class ToolLimitError(ChatError):
    """O modelo gastou todas as rodadas de ferramenta sem dar a resposta final."""


@dataclass(frozen=True)
class _HttpRequest:
    """Requisição mínima usada pelo cliente e pelos dublês de teste."""

    url: str
    data: bytes = field(repr=False)
    headers: Mapping[str, str] = field(repr=False)
    method: str

    def get_header(self, name: str) -> str | None:
        """Retorna um cabeçalho sem expor a requisição inteira."""
        wanted = name.lower()
        return next((v for k, v in self.headers.items() if k.lower() == wanted), None)


@dataclass(frozen=True)
class ChatConfig:
    """Destino e credencial do OmniRoute; a chave fica fora de `repr`."""

    base_url: str
    api_key: str = field(repr=False)
    model: str = "agente-whatsapp"

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "ChatConfig":
        """Lê `OMNIROUTE_URL`, `OMNIROUTE_KEY_FILE` e, opcional, `OMNIROUTE_MODEL`."""
        values = environ if environ is not None else os.environ
        url = values.get("OMNIROUTE_URL", "").strip().rstrip("/")
        key_file = values.get("OMNIROUTE_KEY_FILE", "").strip()
        model = values.get("OMNIROUTE_MODEL", "agente-whatsapp").strip() or "agente-whatsapp"
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.query:
            raise ChatError("OMNIROUTE_URL inválida")
        if parsed.username or parsed.password or parsed.fragment:
            raise ChatError("OMNIROUTE_URL não pode conter credenciais")
        if not key_file:
            raise ChatError("OMNIROUTE_KEY_FILE é obrigatório")
        if not _MODEL.fullmatch(model):
            raise ChatError("OMNIROUTE_MODEL inválido")
        try:
            api_key = Path(key_file).read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            raise ChatError("Não foi possível ler o arquivo da chave do OmniRoute") from None
        if not _KEY_FORMAT.fullmatch(api_key):
            raise ChatError("Arquivo da chave do OmniRoute com formato inválido")
        return cls(url, api_key, model)


class ChatClient:
    """Cliente síncrono de `/v1/chat/completions`, sempre com `stream` explícito."""

    _stream = False

    def __init__(
        self,
        config: ChatConfig,
        *,
        opener: Callable[..., Any] | None = None,
        timeout: float = 120.0,
    ) -> None:
        """Cria o cliente; `opener` existe para testes sem rede.

        O prazo padrão cobre o primeiro pedido a frio do modelo local (cerca de 41 s).
        """
        self._config = config
        self._opener = opener
        self._timeout = timeout
        self.last_model: str | None = None
        self.last_usage: dict[str, int] | None = None

    @property
    def current_model(self) -> str:
        """Nome do modelo atualmente configurado no cliente."""
        return self._config.model

    def set_model(self, model: str) -> str:
        """Atualiza o modelo configurado após validar o identificador."""
        cleaned = model.strip()
        if not _MODEL.fullmatch(cleaned):
            raise ChatError("Nome de modelo inválido")
        self._config = replace(self._config, model=cleaned)
        return cleaned

    def complete(self, messages: list[dict[str, Any]]) -> str:
        """Envia a conversa e retorna o texto da resposta."""
        content = self.complete_message(messages).get("content")
        if not isinstance(content, str) or not content.strip():
            raise ChatError("Resposta do modelo vazia ou inválida")
        return content.strip()

    def warm(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None) -> None:
        """Pede 1 token só para o servidor processar e guardar o prefixo; falha é ignorada."""
        saved = self.last_model, self.last_usage  # o aquecimento não é uma resposta do dono
        try:
            self.complete_message(messages, tools, max_tokens=1)
        except ChatError as error:
            _LOGGER.info("aquecimento do prompt falhou: %s", error)
        finally:
            self.last_model, self.last_usage = saved

    def complete_message(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 700,
        tool_choice: str | None = None,
    ) -> dict[str, Any]:
        """Envia a conversa, com ferramentas se houver, e devolve a mensagem do modelo."""
        payload: dict[str, Any] = {
            "model": self._config.model,
            "messages": messages,
            "stream": self._stream,
            "max_tokens": max_tokens,
        }
        if tools:
            payload["tools"] = tools
            if tool_choice:
                payload["tool_choice"] = tool_choice
        request = _HttpRequest(
            f"{self._config.base_url}/v1/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self._config.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        result = self._read_result(request)
        reported = result.get("model")
        self.last_model = (
            reported if isinstance(reported, str) and _REPORTED_MODEL.fullmatch(reported) else None
        )
        usage = result.get("usage")
        if isinstance(usage, Mapping):
            prompt_tokens = usage.get("prompt_tokens")
            completion_tokens = usage.get("completion_tokens")
            self.last_usage = (
                {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens}
                if type(prompt_tokens) is int
                and type(completion_tokens) is int
                and prompt_tokens >= 0
                and completion_tokens >= 0
                else None
            )
        else:
            self.last_usage = None
        choices = result.get("choices")
        first = choices[0] if isinstance(choices, list) and choices else None
        message = first.get("message") if isinstance(first, Mapping) else None
        if not isinstance(message, dict):
            raise ChatError("Resposta do modelo vazia ou inválida")
        return message

    def _read_result(self, request: _HttpRequest) -> dict[str, Any]:
        return self._read_json(self._open(request))

    def _open(self, request: _HttpRequest) -> Any:
        try:
            if self._opener is not None:
                return self._opener(request, timeout=self._timeout)
            parsed = urlsplit(request.url)
            https = parsed.scheme == "https"
            factory = http.client.HTTPSConnection if https else http.client.HTTPConnection
            connection = factory(parsed.netloc, timeout=self._timeout)
            connection.request(
                request.method, parsed.path, body=request.data, headers=dict(request.headers)
            )
            return connection.getresponse()
        except (http.client.HTTPException, OSError):
            raise ChatError("Falha na chamada ao OmniRoute") from None

    @staticmethod
    def _read_json(response: Any) -> dict[str, Any]:
        status = getattr(response, "status", 200)
        try:
            raw = response.read(_MAX_RESPONSE_BYTES + 1)
            if hasattr(response, "close"):
                response.close()
            if status != 200:
                raise ChatError("O OmniRoute recusou a chamada", status=status)
            if len(raw) > _MAX_RESPONSE_BYTES:
                raise ChatError("Resposta do OmniRoute acima do limite")
            result = json.loads(raw.decode("utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            raise ChatError("Resposta inválida do OmniRoute") from None
        if not isinstance(result, dict):
            raise ChatError("Resposta inválida do OmniRoute")
        return result


class Conversation:
    """Memória curta da conversa, só em RAM: some quando o processo reinicia.

    Com `tools`, o modelo pode chamar ferramentas até `_MAX_TOOL_ROUNDS` vezes por resposta.
    Só o texto final entra na memória: resultados intermediários não voltam ao contexto.
    """

    def __init__(
        self,
        client: ChatClient,
        *,
        max_turns: int = _MAX_TURNS,
        tools: ToolRunner | None = None,
        system_prompt: str = SYSTEM_PROMPT,
        clock: Callable[[], float] = time.perf_counter,
        write_gate: WriteGate | None = None,
        context_tokens: int = _DEFAULT_CONTEXT_TOKENS,
    ) -> None:
        """Cria a conversa; guarda no máximo `max_turns` trocas anteriores.

        `context_tokens` é a janela do modelo, só para o `/contexto`.
        """
        self._context_tokens = context_tokens
        self._clock = clock
        self._stats = {"rounds": 0, "discovery_s": 0.0, "model_s": 0.0, "tools_s": 0.0}
        self._client = client
        self._max_turns = max(1, max_turns)
        self._tools = tools
        self._system_prompt = system_prompt
        self._history: list[dict[str, str]] = []
        self._pinned: list[str] = []
        self._untrusted = False
        self._write_gate = write_gate
        self._tool_calls_this_turn = 0
        self._warmup = False
        self._trace: list[str] = []  # ferramentas desta resposta: "nome -> 1ª linha do resultado"
        self._traces: deque[tuple[bool, list[str]]] = deque(
            maxlen=3
        )  # (privado, linhas) por resposta

    _ran_no_repeat = False  # por resposta: alguma ferramenta de `_NO_REPEAT_TOOLS` já rodou

    @property
    def last_model(self) -> str | None:
        """Modelo que o OmniRoute informou na última resposta (não verificável por nós)."""
        return getattr(self._client, "last_model", None)

    @property
    def current_model(self) -> str | None:
        """Modelo atualmente configurado para as próximas chamadas."""
        return getattr(self._client, "current_model", None)

    def set_model(self, model: str) -> str:
        """Troca o modelo ativo no cliente para as próximas mensagens."""
        setter = getattr(self._client, "set_model", None)
        if not callable(setter):
            raise ChatError("Cliente não suporta troca de modelo em runtime")
        return str(setter(model))

    @property
    def last_stats(self) -> dict[str, float]:
        """Rodadas de modelo e segundos de modelo e de ferramentas da última resposta (sem texto)."""
        return dict(self._stats)

    @property
    def last_read_private(self) -> bool:
        """Marca de privacidade deixada pelas ferramentas na mensagem mais recente."""
        return bool(getattr(self._tools, "read_private", False))

    def reply(
        self, text: str, *, max_chars: int = _MAX_USER_CHARS, continue_turn: bool = False
    ) -> str:
        """Responde a uma mensagem; só registra a troca se o modelo respondeu.

        `max_chars` só sobe para a mensagem que leva um documento enviado pelo dono.
        `continue_turn` retoma após escrita sem zerar as guardas de leitura do pedido.
        """
        if not isinstance(text, str) or not text.strip():
            raise ChatError("Mensagem vazia")
        question = {"role": "user", "content": text.strip()[:max_chars]}
        begin = getattr(self._tools, "begin_message", None)
        if callable(begin) and not continue_turn:
            begin()
        select = getattr(self._tools, "select_for_message", None)
        complaint = _is_complaint(question["content"], bool(self._history))
        if callable(select):  # a queixa ativa o grupo `chamados` mesmo sem a palavra "chamado"
            select(question["content"] + (" chamado" if complaint else ""))
        if _STANDING.search(question["content"]):
            self._pinned = [*self._pinned, question["content"][:_PINNED_CHARS]][-_MAX_PINNED:]
        system = self._system_prompt + (_COMPLAINT_HINT if complaint else "")
        selected_groups = getattr(self._tools, "selected_groups", frozenset())
        if isinstance(selected_groups, frozenset) and "tesouraria" in selected_groups:
            system += _TESOURARIA_MAP_PROMPT
        if _OPEN_REQUEST.search(_claim_text(question["content"])):
            system += _PC_MAP_PROMPT
        if _AGENT_REQUEST.search(_claim_text(question["content"])):
            system += _AGENT_MAP_PROMPT
        if self._pinned:  # a memória curta esquece; instruções permanentes ficam no sistema
            lista = "\n- ".join(self._pinned)
            system += f"\n\nInstruções permanentes do dono nesta conversa:\n- {lista}"
        messages = [{"role": "system", "content": system}, *self._history, question]
        self._ran_no_repeat = False
        if not continue_turn:
            self._trace = []
        with (
            self._write_gate.track_turn(question["content"], continuation=continue_turn)
            if self._write_gate
            else nullcontext() as turn
        ):
            answer = self._answer(messages)[:_MAX_REPLY_CHARS]
            answer = self._guard_tesouraria_lookup(messages, answer)
            for _ in range(2):  # o modelo pediu "sim" no chat em vez de chamar a ferramenta
                if not self._asks_instead_of_calling(question["content"], answer, turn):
                    break
                retry = [*messages, {"role": "assistant", "content": answer}]
                retry.append({"role": "user", "content": _NUDGE})
                answer = self._answer(retry)[:_MAX_REPLY_CHARS]
            guarded = self._guard_write_claim(question["content"], answer, turn)
            if guarded == _NO_PENDING and guarded != answer and not self._ran_no_repeat:
                # Alegou "enviado" sem pedido pendente: uma nova tentativa chamando a ferramenta.
                retry = [*messages, {"role": "assistant", "content": answer}]
                retry.append({"role": "user", "content": _NUDGE})
                answer = self._answer(retry)[:_MAX_REPLY_CHARS]
                guarded = self._guard_write_claim(question["content"], answer, turn)
            answer = self._guard_action_claim(messages, guarded, turn)
            answer = self._offer_chamado(answer, turn)
        self._traces.append((self.last_read_private, self._trace))
        answer = re.sub(
            r"\b(?:responda|envie|digite|escreva|mande)\s+CONFIRMO\s+ESCRITA\b[.!]?",
            "Toque em Confirmar ou reaja 👍 no cartão do pedido.",
            answer,
            flags=re.IGNORECASE,
        )
        self._history += [question, {"role": "assistant", "content": answer}]
        self._trim()
        return answer

    def _guard_tesouraria_lookup(self, messages: list[dict[str, Any]], answer: str) -> str:
        """Se o grupo `tesouraria` foi selecionado e o modelo respondeu sem ferramenta, exige busca."""
        selected = getattr(self._tools, "selected_groups", None)
        executed = getattr(self._tools, "executed_tools", None)
        if (
            self._ran_no_repeat
            or self._tool_calls_this_turn > 0
            or not isinstance(selected, frozenset)
            or "tesouraria" not in selected
            or not isinstance(executed, frozenset)
            or not executed.isdisjoint(_TESOURARIA_TOOLS)
        ):
            return answer
        _LOGGER.warning("pergunta de tesouraria sem consulta; exigindo tesouraria_buscar")
        retry = [
            *messages,
            {"role": "assistant", "content": answer},
            {"role": "user", "content": _TESOURARIA_NUDGE},
        ]
        return self._answer(retry)[:_MAX_REPLY_CHARS]

    def _offer_chamado(self, answer: str, turn: object) -> str:
        """Resposta "não consigo/não tenho ferramenta" ganha a oferta de Chamado (em código, não no prompt)."""
        if self._tools is None or (self._write_gate and self._write_gate.pending_for_turn(turn)):
            return answer
        if _is_gap(answer):
            return answer + _GAP_OFFER
        return answer

    def evidence_text(self) -> str:
        """Ferramentas e resultados curtos das últimas respostas, para o Chamado; vazio se leu dado privado."""
        lines = [
            line
            for private, entries in self._traces
            for line in entries
            if not line.startswith(_EVIDENCE_SKIP)
            and (not private or line.startswith(_EVIDENCE_ACTIONS))
        ]
        return "; ".join(lines)[:_EVIDENCE_CHARS]

    def _trim(self) -> None:
        """Corta em blocos: só passando de `max_turns` + um terço volta a `max_turns`.

        Assim o começo do histórico muda poucas vezes e o llama.cpp reaproveita o prefixo.
        """
        if len(self._history) > 2 * (self._max_turns + self._max_turns // 3):
            del self._history[: -2 * self._max_turns]

    def _asks_instead_of_calling(self, question: str, answer: str, turn: object) -> bool:
        """Pedido de escrita respondido com pergunta no chat, sem pedido pendente no turno."""
        # Só o que o dono escreveu conta: texto citado (documento, vídeo) não é pedido de escrita.
        if self._ran_no_repeat or not _WRITE_REQUEST.search(
            _QUOTED_TEXT.sub(" ", _claim_text(question))
        ):
            return False
        if self._write_gate and self._write_gate.pending_for_turn(turn):
            return False
        claim = _claim_text(answer)
        if _PENDING_CLAIM.search(claim):
            return False  # alegação já tratada pela trava
        return bool(_ASKS_IN_CHAT.search(claim)) or answer.rstrip().endswith("?")

    def _guard_write_claim(self, question: str, answer: str, turn: object) -> str:
        """Bloqueia as alegações conhecidas somente em pedidos de escrita do turno atual."""
        request = _claim_text(question)
        intent = _QUOTED_TEXT.sub(" ", request)
        claim = _claim_text(answer)
        has_pending = bool(self._write_gate and self._write_gate.pending_for_turn(turn))
        # "Confirmação registrada" sem pedido nem ferramenta vale para qualquer texto do dono:
        # a decisão pelo cartão é tratada antes do modelo, que nunca registra confirmação.
        if (
            _CONFIRMATION_CLAIM.search(claim)
            and self._tool_calls_this_turn == 0
            and not has_pending
        ):
            _LOGGER.warning("alegação de escrita sem evidência no turno; resposta substituída")
            return _NO_PENDING
        if not _WRITE_REQUEST.search(request) or (
            _FLOW_QUESTION.search(intent) and not _WRITE_COMMAND.search(intent)
        ):
            return answer
        replacement = None
        if _PENDING_CLAIM.search(claim) and not has_pending:
            replacement = _NO_PENDING
        elif _COMPLETED_CLAIM.search(claim) and self._tool_calls_this_turn == 0:
            replacement = _NO_ACTION
        if replacement is not None:
            _LOGGER.warning("alegação de escrita sem evidência no turno; resposta substituída")
            return replacement
        return answer

    def _false_action(self, answer: str) -> tuple[str, str] | None:
        """(ferramenta, rótulo) da primeira ação alegada que não rodou neste pedido do dono."""
        executed = getattr(self._tools, "executed_tools", None)
        if not isinstance(executed, frozenset):
            return None  # sem catálogo MCP não há como comprovar nem desmentir
        return _false_claim(answer, executed)

    def _guard_action_claim(self, messages: list[dict[str, Any]], answer: str, turn: object) -> str:
        """Ação no PC alegada sem execução: uma correção ao modelo; se insistir, texto fixo."""
        false = self._false_action(answer)
        if false is None:
            return answer
        tool, label = false
        pending = bool(self._write_gate and self._write_gate.pending_for_turn(turn))
        _LOGGER.warning("alegação de %s sem execução; pedindo correção ao modelo", tool)
        if not self._ran_no_repeat:
            fix = (
                "ainda aguarda a aprovação no cartão; não chame a ferramenta de novo"
                if pending
                else "não aconteceu; se faltou chamar a ferramenta, chame agora"
            )
            retry = [*messages, {"role": "assistant", "content": answer}]
            retry.append(
                {
                    "role": "user",
                    "content": f"Correção do sistema: {label} {fix}. "
                    "Reescreva a resposta sem dizer que fez.",
                }
            )
            answer = self._answer(retry)[:_MAX_REPLY_CHARS]
            if self._false_action(answer) is None:
                return answer
            pending = bool(self._write_gate and self._write_gate.pending_for_turn(turn))
        _LOGGER.warning("alegação de %s sem execução; resposta substituída", tool)
        return _STILL_PENDING if pending else _NO_ACTION

    def describe_context(self) -> str:
        """Estima histórico, sistema e definições de ferramentas sem expor conteúdo."""
        tokens = estimate_tokens("".join(message["content"] for message in self._history))
        system = estimate_tokens(self._system_prompt)
        window = f"{self._context_tokens} tokens ({self._context_tokens // 1024}K)"
        try:
            definitions = self._tools.definitions() if self._tools is not None else []
            tools = (
                estimate_tokens(json.dumps(definitions, ensure_ascii=False)) if definitions else 0
            )
            tool_report = f"Ferramentas: {tools} tokens estimados."
            total = f"{tokens + system + tools} / {window}"
        except Exception as error:  # metadados indisponíveis não podem produzir total falso
            _LOGGER.warning("contexto: catálogo indisponível: %s", type(error).__name__)
            tool_report = "Ferramentas: indisponíveis."
            total = f"indisponível / {window}"
        return (
            f"Histórico: {len(self._history) // 2} turnos; "
            f"{tokens} tokens estimados; limite: {self._max_turns} turnos.\n"
            f"Prompt de sistema: {system} tokens estimados.\n{tool_report}\n"
            f"Total estimado: {total}.\n"
            "Estimativa da base: pergunta, resultados intermediários e overhead do protocolo "
            "são adicionais."
        )

    def describe_available(self) -> str:
        """Consulta o inventário opcional das ferramentas sem chamar o modelo."""
        describe = getattr(self._tools, "describe_available", None)
        return describe() if callable(describe) else "Ferramentas não configuradas."

    def clear(self) -> None:
        """Esvazia a memória curta da conversa, sem acessar sistemas externos."""
        self._history.clear()
        self._pinned.clear()
        self._untrusted = False
        clear = getattr(self._tools, "clear_session_privacy", None)
        if callable(clear):
            clear()
        if self._warmup:
            self.warm_up_async()

    def enable_warmup(self) -> None:
        """Liga o aquecimento do prefixo (início e /zerar) e dispara o primeiro agora."""
        self._warmup = True
        self.warm_up_async()

    def warm_up(self) -> None:
        """Manda ao modelo o prompt de sistema, as ferramentas-base e o histórico, sem responder.

        O mesmo prefixo de uma mensagem sem palavra-chave; o primeiro pedido real reaproveita o cache.
        """
        warm = getattr(self._client, "warm", None)
        if not callable(warm):
            return
        try:
            definitions = self._tools.definitions() if self._tools is not None else None
            messages = [
                {"role": "system", "content": self._system_prompt},
                *self._history,
                {"role": "user", "content": "."},
            ]
            warm(messages, definitions)
        except Exception as error:  # aquecer é opcional e nunca pode derrubar a conversa
            _LOGGER.info("aquecimento do prompt falhou: %s", type(error).__name__)

    def warm_up_async(self) -> None:
        """`warm_up` em thread daemon, para não atrasar nem bloquear a mensagem do dono."""
        threading.Thread(target=self.warm_up, name="chargar-warmup", daemon=True).start()

    def mark_untrusted(self) -> None:
        """Mídia e respostas externas bloqueiam envio a agentes até /zerar."""
        self._untrusted = True

    def mark_private(self) -> None:
        """Documento do dono na conversa: dado não confiável e privado, que bloqueia nuvem e
        `delegar` em todas as mensagens até o /zerar."""
        self._untrusted = True
        hold = getattr(self._tools, "hold_private", None)
        if callable(hold):
            hold()

    @property
    def session_send_allowed(self) -> bool:
        """Guarda persistente, sem transmitir estado ou conteúdo à ponte."""
        return not self._untrusted and getattr(self._tools, "session_send_allowed", True) is True

    def inject(self, question: str, answer: str, *, max_chars: int = _MAX_REPLY_CHARS) -> None:
        """Injeta um par pergunta/resposta no histórico sem chamar o modelo.

        Usado para registrar a descrição de uma imagem (gerada localmente) como
        se fosse um turno normal, de modo que a mensagem de texto seguinte veja
        o contexto da foto.  As mesmas regras de truncamento e rotatividade da
        memória curta se aplicam.
        """
        if not isinstance(question, str) or not question.strip():
            raise ChatError("Pergunta injetada vazia")
        if not isinstance(answer, str) or not answer.strip():
            raise ChatError("Resposta injetada vazia")
        self._history += [
            {"role": "user", "content": question.strip()[:_MAX_USER_CHARS]},
            {"role": "assistant", "content": answer.strip()[:max_chars]},
        ]
        self._trim()

    def _timed_model(self, call: Callable[..., Any], *args: Any) -> Any:
        """Roda uma chamada ao modelo contando rodada e tempo, mesmo se ela falhar."""
        started = self._clock()
        try:
            return call(*args)
        finally:
            self._stats["rounds"] += 1
            self._stats["model_s"] += self._clock() - started

    def _answer(self, messages: list[dict[str, Any]]) -> str:
        """Texto final do modelo; sem ferramentas, é uma chamada simples."""
        self._stats = {"rounds": 0, "discovery_s": 0.0, "model_s": 0.0, "tools_s": 0.0}
        self._tool_calls_this_turn = 0
        if self._tools is None:
            return self._timed_model(self._client.complete, messages)
        working = list(messages)
        nudged = False
        for _ in range(_MAX_TOOL_ROUNDS):
            started = self._clock()
            definitions = self._tools.definitions()  # pode consultar os servidores MCP
            self._stats["discovery_s"] += self._clock() - started
            extra = (
                ("required",)
                if getattr(self._tools, "forced_tool_call", False) and working[-1]["role"] != "tool"
                else ()
            )
            message = self._timed_model(
                self._client.complete_message,
                working,
                definitions,
                *(() if not extra else (700, *extra)),
            )
            calls = _tool_calls(message)
            if not calls:
                content = message.get("content")
                if isinstance(content, str) and content.strip():
                    return content.strip()
                # Depois das ferramentas o modelo às vezes devolve texto vazio: pede uma vez.
                if nudged or working[-1]["role"] != "tool":
                    raise ChatError("Resposta do modelo vazia ou inválida")
                nudged = True
                working.append({"role": "user", "content": _FINAL_ANSWER_REQUEST})
                continue
            working.append({"role": "assistant", "content": "", "tool_calls": calls})
            for call in calls:
                function = call["function"]
                started = self._clock()
                try:
                    self._tool_calls_this_turn += 1
                    self._ran_no_repeat |= function["name"] in _NO_REPEAT_TOOLS
                    result = self._tools.run(function["name"], function["arguments"])
                    first = (str(result).splitlines() or [""])[0][:_EVIDENCE_LINE_CHARS]
                    self._trace.append(f"{function['name']} -> {first}")
                finally:
                    self._stats["tools_s"] += self._clock() - started
                working.append({"role": "tool", "tool_call_id": call["id"], "content": result})
        # Rodadas esgotadas com resultados na mão: força a resposta final, sem ferramentas.
        if working[-1]["role"] == "tool":
            working.append({"role": "user", "content": _FINAL_ANSWER_REQUEST})
            return self._timed_model(self._client.complete, working)
        raise ToolLimitError("O modelo excedeu o limite de chamadas de ferramenta")


# O Qwen 3.5 às vezes vaza a marcação de chamada (`</task></function><tool_call>...`) para dentro do
# valor de um argumento (28/11); o texto é cortado no primeiro marcador, antes de cartão e execução.
_TOOL_MARKUP = re.compile(
    r"</?(?:tool_call|function|parameter|task|arg_value)\b|<(?:function|parameter)="
)


def _strip_tool_markup(arguments: str, name: str) -> str:
    """Corta valores de argumento no primeiro marcador de chamada vazado; JSON inválido passa igual."""
    if _TOOL_MARKUP.search(arguments) is None:
        return arguments
    try:
        data = json.loads(arguments)
    except ValueError:
        return arguments
    if not isinstance(data, dict):
        return arguments
    cleaned = {
        key: _TOOL_MARKUP.split(value, maxsplit=1)[0].rstrip() if isinstance(value, str) else value
        for key, value in data.items()
    }
    if cleaned != data:
        _LOGGER.warning("marcação de chamada vazada em argumento de %s; texto cortado", name)
    return json.dumps(cleaned, ensure_ascii=False)


def _tool_calls(message: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Normaliza as chamadas de ferramenta da resposta no formato OpenAI."""
    raw = message.get("tool_calls")
    if not raw:
        return []
    if not isinstance(raw, list):
        raise ChatError("Resposta inválida do OmniRoute")
    calls = []
    for item in raw:
        function = item.get("function") if isinstance(item, Mapping) else None
        if not isinstance(item, Mapping) or not isinstance(item.get("id"), str):
            raise ChatError("Resposta inválida do OmniRoute")
        if not isinstance(function, Mapping) or not isinstance(function.get("name"), str):
            raise ChatError("Resposta inválida do OmniRoute")
        arguments = function.get("arguments", "{}")
        if not isinstance(arguments, str):
            arguments = json.dumps(arguments, ensure_ascii=False)
        arguments = _strip_tool_markup(arguments, function["name"])
        calls.append(
            {
                "id": item["id"],
                "type": "function",
                "function": {"name": function["name"], "arguments": arguments},
            }
        )
    return calls
