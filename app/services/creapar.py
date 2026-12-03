"""Deixa o sistema pronto para a Creapar vender site / landing page a pequenos negócios.

Uso (no servidor): python -m app.cli preparar-creapar

- arquiva a Brafort10 (os dados ficam; dá para reativar em Clientes);
- cria o cliente Creapar, ou atualiza o que já existe;
- grava a oferta, as instruções da IA e o modo "passar para o time quando topar";
- cria os segmentos por tipo de serviço, com palavras-chave e roteiro (Atenção, Interesse, Desejo, Ação);
- cria a campanha "Site/LP — Pequenos negócios" em rascunho, com aberturas e follow-ups.

Pode rodar de novo: atualiza os textos e não duplica nada. Não conecta números nem ativa a campanha.
As funções alteram a sessão mas não fazem commit.
"""

import logging

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Campanha, Cliente, Porte, Segmento
from app.services import campanhas, clientes, config_sistema, roteiros
from app.services.roteiros import SegmentoLido
from app.tenancy import no_cliente

logger = logging.getLogger(__name__)

NOME_CLIENTE = "Creapar"
CLIENTE_ANTIGO = "Brafort10"
NOME_CAMPANHA = "Site/LP — Pequenos negócios"
FOCO = "Site ou landing page, R$ 59/mês"

CONFIG = {
    "empresa_nome": "Creapar",
    "atendente_nome": "Júlia",
    "economia_texto": "menos de R$ 2 por dia",
    "acao_passar_para_time": True,
    "campanha_oferta": (
        "Site profissional ou landing page para pequenos negócios, feito pela {marca} e no ar em até 48 horas depois "
        "da aprovação: domínio próprio (.com.br), botão de WhatsApp, mapa, fotos, lista de serviços e avaliações do "
        "Google, tudo pronto para celular. Plano mensal: R$ 59 por mês, sem taxa de entrada, com hospedagem, domínio e "
        "até 2 alterações por mês incluídos (fidelidade de 12 meses). À vista: R$ 597 com o primeiro ano incluso. "
        "Convite: uma prévia grátis do site da empresa, sem compromisso."
    ),
    "campanha_instrucoes": "\n".join([
        "Você é {atendente}, da {marca}, que cria sites e landing pages para pequenos negócios.",
        "- A empresa foi encontrada no Google Maps e não tem site próprio (no máximo Instagram, Facebook ou WhatsApp).",
        "- Objetivo: o lead aceitar a prévia grátis ou fechar o plano. Quando ele topar, passe para o time.",
        "- Benefícios que pode citar: aparecer quando alguém procura o serviço no Google, passar mais confiança, "
        "ter um link com serviços, fotos, endereço e WhatsApp para mandar aos clientes, e receber pedidos direto no WhatsApp.",
        "- Site ou landing page: o site de uma página serve para a maioria. A landing page é para quem quer divulgar "
        "um serviço ou promoção, ou anunciar no Google e no Instagram. O preço é o mesmo.",
        "- Preço, quando perguntarem ou na Ação: R$ 59 por mês sem taxa de entrada (12 meses), ou R$ 597 à vista com o "
        "primeiro ano incluso. Domínio, hospedagem e até 2 alterações por mês estão incluídos.",
        "- Não dê desconto nem mude condições: isso é com o time (passe para humano se o lead insistir).",
        "- \"Já tenho Instagram\": ótimo, o site leva para ele; mas quem pesquisa no Google não encontra o Instagram.",
        "- \"Tá caro\": dá {economia}, e um cliente novo por mês já paga o site.",
        "- \"Não tenho tempo\": o lead não precisa fazer nada; a {marca} monta com o que já está no Google e ele só aprova.",
        "- \"Vou pensar\": ofereça a prévia grátis para ele ver com calma, sem compromisso.",
        "- \"Já tenho site\": confirme o endereço; se for um site próprio, agradeça e encerre (desqualificar_lead).",
        "- Não prometa primeiro lugar no Google, quantidade de clientes nem prazo menor que 48 horas após a aprovação.",
    ]),
}

ABERTURAS = [
    "{Oi|Olá}, tudo bem? Vi a {empresa} no Google Maps aqui em {cidade} e reparei que vocês ainda não têm site. "
    "Posso te mostrar como ficaria o de vocês?",
    "{Oi|Olá}! Encontrei a {empresa} pesquisando no Google Maps. Vocês já pensaram em ter um site próprio, "
    "com botão de WhatsApp? {Posso te mostrar uma ideia?|Posso te mandar um exemplo?}",
    "{Oi|Olá}, tudo certo? Falo com a {empresa}? Vi vocês no Google Maps e tenho uma ideia rápida para "
    "aparecerem melhor no Google. Posso te contar?",
]

FOLLOWUPS = {
    1: "Oi, passando de novo por aqui 🙂 A {empresa} tem boas avaliações no Google, mas quem pesquisa acaba "
       "chegando em quem tem site. Quer que eu monte uma prévia grátis do site de vocês?",
    2: "Só para não deixar passar: a prévia do site da {empresa} é grátis e sem compromisso. "
       "Se gostar, fica no ar em 48 horas. Posso fazer?",
    3: "Última mensagem, prometo! Se um dia quiserem um site para a {empresa}, é só me chamar aqui. Sucesso!",
}

# Tipo de serviço -> (palavras-chave na categoria do Google Maps ou no termo da busca, roteiro do pequeno porte)
SEGMENTOS: dict[str, tuple[str, dict[str, str]]] = {
    "Serviços de urgência": (
        "desentupidora, desentupimento, chaveiro, guincho, reboque, eletricista, encanador, bombeiro hidráulico, "
        "vidraçaria, vidraceiro, dedetizadora, dedetização, ar condicionado, climatização, refrigeração, serralheria, "
        "serralheiro, assistência técnica, conserto, manutenção",
        {
            "atencao": "Aqui é [Seu Nome], da Creapar. A gente cria sites para quem presta serviço na região. "
                       "Hoje a maioria dos clientes de vocês chega por indicação ou pelo Google?",
            "interesse": "Quem tem uma urgência pesquisa no Google e liga para o primeiro que passa confiança. "
                         "Sem site, a {empresa} fica atrás de quem tem.",
            "desejo": "Um site simples, com os serviços, a região que vocês atendem, as avaliações e um botão de "
                      "WhatsApp, faz o cliente chamar na hora. Fica no ar em 48 horas.",
            "acao": "Posso montar uma prévia grátis do site de vocês para você ver como fica? Sem compromisso.",
        },
    ),
    "Beleza e estética": (
        "barbearia, barbeiro, salão de beleza, cabeleireiro, cabeleireira, manicure, pedicure, unhas, nail, "
        "estética, esteticista, sobrancelha, design de sobrancelha, cílios, depilação, maquiagem, spa, massagem",
        {
            "atencao": "Aqui é [Seu Nome], da Creapar. A gente cria sites para salões e estúdios. "
                       "Hoje as clientes de vocês marcam mais pelo WhatsApp ou pelo Instagram?",
            "interesse": "Muita gente pesquisa no Google por um salão perto de casa, e o Instagram não aparece nessa busca.",
            "desejo": "Um site com os serviços, os preços, fotos dos trabalhos e um botão para agendar pelo WhatsApp "
                      "passa confiança e traz cliente nova. Fica no ar em 48 horas.",
            "acao": "Posso montar uma prévia grátis do site de vocês para você ver como fica? Sem compromisso.",
        },
    ),
    "Automotivo": (
        "oficina, mecânica, mecânico, auto elétrica, autoelétrica, funilaria, pintura automotiva, borracharia, "
        "pneus, lava rápido, lava jato, estética automotiva, martelinho de ouro, alinhamento, retífica, autopeças, "
        "som automotivo, insulfilm",
        {
            "atencao": "Aqui é [Seu Nome], da Creapar. A gente cria sites para oficinas e serviços automotivos. "
                       "Os clientes de vocês chegam mais por indicação ou procurando no Google?",
            "interesse": "Quando o carro dá problema, a pessoa procura no Google uma oficina perto. "
                         "Quem tem site, com serviços e avaliações, sai na frente.",
            "desejo": "Um site com os serviços, as marcas que vocês atendem, fotos, avaliações e um botão de WhatsApp "
                      "para pedir orçamento. Fica no ar em 48 horas.",
            "acao": "Posso montar uma prévia grátis do site de vocês para você ver como fica? Sem compromisso.",
        },
    ),
    "Pet": (
        "pet shop, petshop, banho e tosa, tosa, veterinário, veterinária, clínica veterinária, hotel para cães, "
        "creche canina, adestrador, adestramento, pet",
        {
            "atencao": "Aqui é [Seu Nome], da Creapar. A gente cria sites para pet shops e clínicas. "
                       "Hoje os clientes marcam banho e consulta mais pelo WhatsApp?",
            "interesse": "Quem acabou de se mudar ou tem um pet novo pesquisa no Google um pet shop perto de casa.",
            "desejo": "Um site com os serviços, os preços do banho e tosa, fotos e um botão de WhatsApp para agendar "
                      "traz cliente novo para a {empresa}. Fica no ar em 48 horas.",
            "acao": "Posso montar uma prévia grátis do site de vocês para você ver como fica? Sem compromisso.",
        },
    ),
    "Saúde e bem-estar": (
        "fisioterapia, fisioterapeuta, psicólogo, psicóloga, nutricionista, dentista, odontologia, consultório, "
        "pilates, academia, personal, podologia, podólogo, fonoaudiólogo, quiropraxia, acupuntura, terapia",
        {
            "atencao": "Aqui é [Seu Nome], da Creapar. A gente cria sites para consultórios e estúdios. "
                       "Os pacientes chegam mais por indicação ou pesquisando no Google?",
            "interesse": "Antes de marcar, o paciente pesquisa no Google e procura alguém que passe confiança.",
            "desejo": "Um site com a sua formação, os atendimentos, o endereço, as avaliações e um botão de WhatsApp "
                      "para marcar consulta. Fica no ar em 48 horas.",
            "acao": "Posso montar uma prévia grátis do site para você ver como fica? Sem compromisso.",
        },
    ),
    "Reformas e construção": (
        "pedreiro, construtora, reforma, reformas, pintor, pintura, marcenaria, marceneiro, gesso, drywall, "
        "marmoraria, granito, piso, porcelanato, telhado, calhas, impermeabilização, materiais de construção, "
        "móveis planejados, vidros, toldos, portão",
        {
            "atencao": "Aqui é [Seu Nome], da Creapar. A gente cria sites para quem trabalha com obra e reforma. "
                       "Hoje os serviços chegam mais por indicação ou pelo Google?",
            "interesse": "Quem vai reformar pesquisa no Google e quer ver fotos de trabalhos antes de pedir orçamento.",
            "desejo": "Um site com fotos das obras, os serviços, a região atendida e um botão de WhatsApp para pedir "
                      "orçamento. Fica no ar em 48 horas.",
            "acao": "Posso montar uma prévia grátis do site de vocês para você ver como fica? Sem compromisso.",
        },
    ),
}


def _preencher_empresa(texto: str) -> str:
    # O roteiro é base para a IA, que já sabe o nome da empresa do lead.
    return texto.replace("{empresa}", "a empresa")


def _cliente_por_nome(db: Session, nome: str) -> Cliente | None:
    return db.scalar(select(Cliente).where(func.lower(Cliente.nome) == nome.lower()))


def preparar(db: Session) -> dict:
    """Arquiva a Brafort10 e monta a Creapar. Retorna um resumo do que fez."""
    resumo = {"brafort_arquivada": False, "cliente_criado": False, "segmentos": 0, "campanha_criada": False}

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
            SegmentoLido(nome=nome, portes={Porte.PEQUENO: {"foco": FOCO, "etapas": {
                etapa: _preencher_empresa(texto) for etapa, texto in etapas.items()}}})
            for nome, (_, etapas) in SEGMENTOS.items()
        ]
        roteiros.importar(db, lidos)
        for nome, (palavras, _) in SEGMENTOS.items():
            db.scalar(select(Segmento).where(Segmento.nome == nome)).palavras_chave = palavras
        resumo["segmentos"] = len(lidos)

        campanha = db.scalar(select(Campanha).where(Campanha.nome == NOME_CAMPANHA))
        textos = campanhas.textos_padrao(db)
        if campanha is None:
            campanha = campanhas.salvar(db, None, nome=NOME_CAMPANHA, nicho="pequenos negócios sem site", **textos)
            for texto in ABERTURAS:
                campanhas.adicionar_mensagem(db, campanha, texto)
            for passo, texto in FOLLOWUPS.items():
                campanhas.adicionar_followup(db, campanha, passo, texto)
            resumo["campanha_criada"] = True
        else:
            campanha.oferta, campanha.prompt_agente = textos["oferta"], textos["prompt_agente"]
        resumo["campanha_id"] = campanha.id
        db.flush()

    logger.info("Creapar preparada", extra=resumo)
    return resumo
