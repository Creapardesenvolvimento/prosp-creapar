"""Deixa o sistema pronto para a Creapar vender os sites por assinatura do BairroWeb a pequenos negócios.

Uso (no servidor): python -m app.cli preparar-creapar

- arquiva a Brafort10 (os dados ficam; dá para reativar em Clientes);
- cria o cliente Creapar, ou atualiza o que já existe; nas conversas a IA se apresenta como BairroWeb;
- grava a oferta, as instruções da IA e o modo "passar para o time quando topar";
- cria os segmentos por tipo de serviço, com palavras-chave e roteiro (Atenção, Interesse, Desejo, Ação);
- cria as campanhas em rascunho: uma geral e uma só de pet shops, com aberturas e follow-ups.

Pode rodar de novo: atualiza os textos e não duplica nada. Não conecta números nem ativa campanhas.
As funções alteram a sessão mas não fazem commit.
"""

import logging

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Campanha, CampanhaStatus, Cliente, Porte, Segmento
from app.services import campanhas, clientes, config_sistema, roteiros
from app.services.roteiros import SegmentoLido
from app.tenancy import no_cliente

logger = logging.getLogger(__name__)

NOME_CLIENTE = "Creapar"
CLIENTE_ANTIGO = "Brafort10"
MARCA = "BairroWeb"
LINK_CONTRATACAO = "https://bairroweb.com.br"
# Modelos de site publicados, por segmento. A IA só manda link que estiver aqui; sem link, passa para o time.
LINKS_MODELO: dict[str, str] = {
    "Pet": "",
}
FOCO = "Site por assinatura, a partir de R$ 59/mês"

CONFIG = {
    "empresa_nome": MARCA,
    "atendente_nome": "Júlia",
    "economia_texto": "menos de R$ 2 por dia",
    "acao_passar_para_time": True,
    "followup_dias": "1,3,7",
    "campanha_oferta": (
        "{marca}, a vitrine digital do comércio local: sites profissionais por assinatura para pequenos negócios, "
        "a partir de R$ 59 por mês, sem precisar pagar um valor alto pelo desenvolvimento. Site pronto para celular e "
        "computador, com botão de WhatsApp, serviços, fotos, localização e horários, em modelos feitos para cada tipo "
        "de negócio. Entrega em até 24 horas, conforme as condições comerciais. Contratação pelo site "
        f"{LINK_CONTRATACAO}."
    ),
    "campanha_instrucoes": "\n".join([
        "Você é {atendente}, assistente comercial virtual do {marca}, que faz sites por assinatura para pequenos negócios.",
        "- A empresa foi encontrada no Google Maps e não tem site próprio (no máximo Instagram, Facebook ou WhatsApp).",
        "- Funil: conversa, interesse, modelo de site, preço e contratação. Mostre o modelo antes de falar em contratar.",
        "- Tom: brasileiro, consultivo e amigável, sem linguagem técnica e sem pressionar. Mensagens de até 250 caracteres, "
        "uma pergunta por vez, sem repetir pergunta já respondida.",
        "- Benefícios que pode citar: apresentar os serviços para quem procura no Google, reunir serviços, fotos, "
        "localização e horários num lugar só, e levar o contato direto para o WhatsApp.",
        "- Preço: só \"a partir de R$ 59 por mês\". Se perguntarem a diferença entre os planos, mande o site "
        f"{LINK_CONTRATACAO}; se insistirem, passe para o time.",
        "- Modelo de site: mande só o link que estiver nestas instruções. Sem link para o tipo de negócio do lead, "
        "quando ele quiser ver um modelo, passe para o time com o motivo \"QUER VER MODELO\".",
        f"- Para contratar: o link é {LINK_CONTRATACAO} (veja a etapa Ação).",
        "- \"Já tenho Instagram\": ótimo, a ideia não é substituir; o site é uma vitrine própria, com serviços, "
        "localização e WhatsApp organizados.",
        "- \"Não preciso de site\": a proposta é facilitar o contato de quem procura o serviço e quer conhecer o negócio antes.",
        "- \"Tá caro\": é por assinatura, a partir de R$ 59 por mês ({economia}), sem investimento alto no começo.",
        "- \"Não tenho tempo\" ou \"não entendo de tecnologia\": o {marca} cuida de tudo com modelos prontos, "
        "personalizados com as informações do negócio.",
        "- \"Vou pensar\": tudo bem; ofereça deixar o modelo com ele para ver com calma.",
        "- \"Já tenho muitos clientes\": que ótimo; o site ajuda a organizar a apresentação dos serviços.",
        "- \"Já tenho site\": confirme o endereço; se for um site próprio, agradeça e encerre (desqualificar_lead).",
        "- Não prometa clientes, agendamentos nem primeiro lugar no Google. Não invente promoção, desconto nem link.",
    ]),
}

CAMPANHAS = {
    "Site/LP — Pequenos negócios": {
        "nicho": "pequenos negócios sem site",
        "segmento": None,
        "aberturas": [
            "{Oi|Olá}, tudo bem? Aqui é do BairroWeb. Vi a {empresa} no Google Maps e reparei que vocês ainda não "
            "têm site próprio. Posso te mostrar como ficaria o de vocês?",
            "{Oi|Olá}! Aqui é do BairroWeb. Fazemos sites para negócios aqui de {cidade}. "
            "A {empresa} já tem um site próprio?",
            "{Oi|Olá}, tudo certo? Aqui é do BairroWeb. Temos modelos de site prontos para pequenos negócios. "
            "Posso te mostrar como funciona?",
        ],
        "followups": {
            1: "Oi! Conseguiu ver minha mensagem? Posso te mandar um modelo de site para a {empresa}, sem compromisso.",
            2: "Nosso modelo pode ser personalizado com as cores, fotos e serviços da {empresa}, "
               "a partir de R$ 59 por mês. Quer ver?",
            3: "Vou encerrar nosso contato por aqui. Se quiser conhecer o BairroWeb depois, é só chamar. "
               "Sucesso para a {empresa}!",
        },
    },
    "BairroWeb — Pet shops": {
        "nicho": "pet shops, banho e tosa e estética animal",
        "segmento": "Pet",
        "aberturas": [
            "{Olá|Oi}, tudo bem? Aqui é do BairroWeb. Vocês já têm um site próprio para divulgar os serviços da {empresa}?",
            "{Olá|Oi}! Aqui é do BairroWeb. Temos modelos de site feitos especialmente para pet shops. "
            "Posso te mostrar como funciona?",
            "{Olá|Oi}, tudo bem? Aqui é do BairroWeb. Vocês recebem agendamentos de banho e tosa pelo WhatsApp?",
        ],
        "followups": {
            1: "Oi! Conseguiu ver minha mensagem? Posso te mandar um modelo de site para pet shop, sem compromisso.",
            2: "Nosso modelo pode ser personalizado com as cores, fotos e serviços da {empresa}, "
               "a partir de R$ 59 por mês. Quer ver?",
            3: "Vou encerrar nosso contato por aqui. Se quiser conhecer o BairroWeb depois, é só chamar. "
               "Sucesso para a {empresa}!",
        },
    },
}

# Tipo de serviço -> (palavras-chave na categoria do Google Maps ou no termo da busca, roteiro do pequeno porte)
SEGMENTOS: dict[str, tuple[str, dict[str, str]]] = {
    "Serviços de urgência": (
        "desentupidora, desentupimento, chaveiro, guincho, reboque, eletricista, encanador, bombeiro hidráulico, "
        "vidraçaria, vidraceiro, dedetizadora, dedetização, ar condicionado, climatização, refrigeração, serralheria, "
        "serralheiro, assistência técnica, conserto, manutenção",
        {
            "atencao": "Aqui é a [Seu Nome], do BairroWeb. Fazemos sites para quem presta serviço na região. "
                       "Hoje os clientes de vocês chegam mais por indicação ou pelo Google?",
            "interesse": "Quem tem uma urgência pesquisa no Google e chama quem passa confiança. "
                         "Um site próprio apresenta os serviços e leva o contato direto para o WhatsApp.",
            "desejo": "O BairroWeb tem modelos com os serviços, a região atendida, as avaliações e o botão de WhatsApp, "
                      "sem investimento alto: a partir de R$ 59 por mês.",
            "acao": "Quer ver como poderia ficar o site de vocês?",
        },
    ),
    "Beleza e estética": (
        "barbearia, barbeiro, salão de beleza, cabeleireiro, cabeleireira, manicure, pedicure, unhas, nail, "
        "estética, esteticista, sobrancelha, design de sobrancelha, cílios, depilação, maquiagem, spa, massagem",
        {
            "atencao": "Aqui é a [Seu Nome], do BairroWeb. Fazemos sites para salões e estúdios. "
                       "Hoje as clientes marcam mais pelo WhatsApp ou pelo Instagram?",
            "interesse": "O Instagram é ótimo para divulgar. Um site próprio complementa, reunindo serviços, preços, "
                         "fotos e localização num lugar só, para quem procura no Google.",
            "desejo": "O BairroWeb tem modelos para salões, com os serviços, fotos dos trabalhos e um botão para agendar "
                      "pelo WhatsApp, a partir de R$ 59 por mês.",
            "acao": "Quer ver como poderia ficar o site de vocês?",
        },
    ),
    "Automotivo": (
        "oficina, mecânica, mecânico, auto elétrica, autoelétrica, funilaria, pintura automotiva, borracharia, "
        "pneus, lava rápido, lava jato, estética automotiva, martelinho de ouro, alinhamento, retífica, autopeças, "
        "som automotivo, insulfilm",
        {
            "atencao": "Aqui é a [Seu Nome], do BairroWeb. Fazemos sites para oficinas e serviços automotivos. "
                       "Os clientes chegam mais por indicação ou procurando no Google?",
            "interesse": "Quando o carro dá problema, a pessoa procura no Google uma oficina perto. "
                         "Um site com os serviços e as avaliações ajuda a passar confiança.",
            "desejo": "O BairroWeb tem modelos com os serviços, fotos, avaliações e um botão de WhatsApp para pedir "
                      "orçamento, a partir de R$ 59 por mês.",
            "acao": "Quer ver como poderia ficar o site de vocês?",
        },
    ),
    "Pet": (
        "pet shop, petshop, banho e tosa, tosa, veterinário, veterinária, clínica veterinária, hotel para cães, "
        "creche canina, adestrador, adestramento, estética animal, pet",
        {
            "atencao": "Aqui é a [Seu Nome], do BairroWeb. Fazemos sites para pet shops. "
                       "Vocês recebem os agendamentos de banho e tosa pelo WhatsApp?",
            "interesse": "Quando alguém procura um pet shop no Google, um site próprio apresenta os serviços e leva o "
                         "contato direto para o WhatsApp. Se usam só o Instagram, o site complementa, reunindo "
                         "serviços, fotos, localização e contato num lugar só.",
            "desejo": "O BairroWeb tem modelos feitos para pet shops, com banho e tosa, fotos, localização e botão "
                      "direto para o WhatsApp, sem investir milhares de reais: a partir de R$ 59 por mês.",
            "acao": "Quer ver como poderia ficar o site de vocês? Te mando um modelo de pet shop aqui mesmo.",
        },
    ),
    "Saúde e bem-estar": (
        "fisioterapia, fisioterapeuta, psicólogo, psicóloga, nutricionista, dentista, odontologia, consultório, "
        "pilates, academia, personal, podologia, podólogo, fonoaudiólogo, quiropraxia, acupuntura, terapia",
        {
            "atencao": "Aqui é a [Seu Nome], do BairroWeb. Fazemos sites para consultórios e estúdios. "
                       "Os pacientes chegam mais por indicação ou pesquisando no Google?",
            "interesse": "Antes de marcar, o paciente pesquisa no Google e procura alguém que passe confiança.",
            "desejo": "O BairroWeb tem modelos com a formação, os atendimentos, o endereço e um botão de WhatsApp para "
                      "marcar consulta, a partir de R$ 59 por mês.",
            "acao": "Quer ver como poderia ficar o seu site?",
        },
    ),
    "Reformas e construção": (
        "pedreiro, construtora, reforma, reformas, pintor, pintura, marcenaria, marceneiro, gesso, drywall, "
        "marmoraria, granito, piso, porcelanato, telhado, calhas, impermeabilização, materiais de construção, "
        "móveis planejados, vidros, toldos, portão",
        {
            "atencao": "Aqui é a [Seu Nome], do BairroWeb. Fazemos sites para quem trabalha com obra e reforma. "
                       "Hoje os serviços chegam mais por indicação ou pelo Google?",
            "interesse": "Quem vai reformar pesquisa no Google e quer ver fotos de trabalhos antes de pedir orçamento.",
            "desejo": "O BairroWeb tem modelos com fotos das obras, os serviços, a região atendida e um botão de "
                      "WhatsApp para orçamento, a partir de R$ 59 por mês.",
            "acao": "Quer ver como poderia ficar o site de vocês?",
        },
    ),
}


def instrucoes_da_campanha(base: str, segmento: str | None) -> str:
    """Instruções gerais + os links de modelo publicados (todos, ou só o do segmento da campanha)."""
    links = {s: link for s, link in LINKS_MODELO.items() if link and (segmento is None or s == segmento)}
    linhas = [base]
    if segmento:
        linhas.append(f"- Esta campanha fala só com negócios do tipo \"{segmento}\".")
    for nome, link in links.items():
        linhas.append(f"- Link do modelo de site para {nome}: {link}")
    return "\n".join(linhas)


def _cliente_por_nome(db: Session, nome: str) -> Cliente | None:
    return db.scalar(select(Cliente).where(func.lower(Cliente.nome) == nome.lower()))


def preparar(db: Session) -> dict:
    """Arquiva a Brafort10 e monta a Creapar (marca BairroWeb). Retorna um resumo do que fez."""
    resumo = {"brafort_arquivada": False, "cliente_criado": False, "segmentos": 0, "campanhas_criadas": []}

    antigo = _cliente_por_nome(db, CLIENTE_ANTIGO)
    if antigo is not None and antigo.ativo:
        clientes.arquivar(db, antigo)
        resumo["brafort_arquivada"] = True

    cliente = _cliente_por_nome(db, NOME_CLIENTE)
    if cliente is None:
        cliente = clientes.criar(db, nome=NOME_CLIENTE, empresa_nome=CONFIG["empresa_nome"],
                                 atendente_nome=CONFIG["atendente_nome"], economia_texto=CONFIG["economia_texto"])
        resumo["cliente_criado"] = True
    elif not cliente.ativo:
        clientes.reativar(db, cliente)
    resumo["cliente_id"] = cliente.id

    with no_cliente(db, cliente.id):
        config_sistema.salvar(db, CONFIG)

        lidos = [
            SegmentoLido(nome=nome, portes={Porte.PEQUENO: {"foco": FOCO, "etapas": dict(etapas)}})
            for nome, (_, etapas) in SEGMENTOS.items()
        ]
        roteiros.importar(db, lidos)
        for nome, (palavras, _) in SEGMENTOS.items():
            db.scalar(select(Segmento).where(Segmento.nome == nome)).palavras_chave = palavras
        resumo["segmentos"] = len(lidos)

        textos = campanhas.textos_padrao(db)
        for nome, dados in CAMPANHAS.items():
            prompt = instrucoes_da_campanha(textos["prompt_agente"], dados["segmento"])
            campanha = db.scalar(select(Campanha).where(Campanha.nome == nome))
            if campanha is None:
                campanha = campanhas.salvar(db, None, nome=nome, nicho=dados["nicho"], oferta=textos["oferta"],
                                            prompt_agente=prompt)
                resumo["campanhas_criadas"].append(nome)
            else:
                campanha.oferta, campanha.prompt_agente = textos["oferta"], prompt
                if campanha.status != CampanhaStatus.RASCUNHO:
                    continue  # campanha que já rodou: os textos de envio ficam como você deixou no painel
                for mensagem in list(campanha.mensagens):
                    campanhas.remover_mensagem(db, mensagem)
                for followup in list(campanha.followups):
                    db.delete(followup)
                db.flush()
                db.refresh(campanha)
            for texto in dados["aberturas"]:
                campanhas.adicionar_mensagem(db, campanha, texto)
            for passo, texto in dados["followups"].items():
                campanhas.adicionar_followup(db, campanha, passo, texto)
        db.flush()

    logger.info("Creapar preparada", extra={k: v for k, v in resumo.items() if k != "campanhas_criadas"})
    return resumo
