"""Creapar: venda que fecha com o time (sem reunião), aviso de lead no WhatsApp e o comando que monta o cliente."""

import pytest
from sqlalchemy import func, select

from agente_fakes import FakeIA, ferramenta, resposta
from app.models import Autor, Campanha, Cliente, Direcao, Etapa, Lead, LeadStatus, Mensagem, Segmento
from app.services import agente, alertas, config_sistema, creapar, ia, roteiros
from app.tenancy import no_cliente

NOTIFICACOES = "+5511988887777"


@pytest.fixture
def fake_ia(monkeypatch):
    fake = FakeIA()
    monkeypatch.setattr(ia, "get_client", lambda: fake)
    return fake


@pytest.fixture
def lead(db, conectado):
    lead = Lead(
        nome="Barbearia do Zé", telefone="+5519999990001", whatsapp_jid="5519999990001@s.whatsapp.net",
        categoria="Barbearia", cidade="Campinas", status=LeadStatus.EM_CONVERSA, numero_id=conectado.id,
        segmento="Beleza e estética", porte="pequeno", etapa=Etapa.ACAO,
    )
    db.add(lead)
    db.flush()
    db.add(Mensagem(lead_id=lead.id, numero_id=conectado.id, direcao=Direcao.SAIDA, autor=Autor.SISTEMA, texto="Oi, tudo bem?"))
    db.add(Mensagem(lead_id=lead.id, numero_id=conectado.id, direcao=Direcao.ENTRADA, autor=Autor.LEAD, texto="Pode fazer a prévia"))
    db.commit()
    return lead


def test_modo_time_tira_a_agenda_e_passa_quando_topa(db, lead, fake_ia, evo):
    config_sistema.salvar(db, {"acao_passar_para_time": "1"})
    fake_ia.fila.append(resposta(ferramenta(
        "passar_para_humano", {"motivo": "TOPOU: quer a prévia do site", "mensagem_ao_lead": "Já te chamo por aqui!"}
    )))
    assert agente.conversar(db, lead) == "humano"
    chamada = fake_ia.chamadas[0]
    nomes = {f["name"] for f in chamada["tools"]}
    assert "agendar_reuniao" not in nomes and "consultar_horarios" not in nomes
    assert "TOPOU:" in chamada["system"] and "Não marque reunião" in chamada["system"]
    assert (lead.status, lead.handoff_motivo) == (LeadStatus.HUMANO_ASSUMIU, "TOPOU: quer a prévia do site")


def test_modo_reuniao_continua_igual(db, lead, fake_ia, evo):
    fake_ia.fila.append(resposta(ferramenta("responder", {"mensagens": ["Posso te mostrar?"], "etapa": "conversa"})))
    agente.conversar(db, lead)
    chamada = fake_ia.chamadas[0]
    assert "agendar_reuniao" in {f["name"] for f in chamada["tools"]}
    assert "consultar_horarios" in chamada["system"]


def test_avisa_o_time_uma_vez(db, lead, evo):
    agente.passar_para_humano(db, lead, "TOPOU: quer o plano mensal")
    assert alertas.avisar_lead_para_time(db, lead) is False  # sem WhatsApp de notificações
    config_sistema.salvar(db, {"notificar_telefone": NOTIFICACOES})
    assert alertas.avisar_lead_para_time(db, lead) is True
    texto = evo.called("send_text")[-1][3]
    assert "Lead topou" in texto and "Barbearia do Zé" in texto and lead.telefone in texto
    assert alertas.avisar_lead_para_time(db, lead) is False  # mesma passagem não avisa de novo


def test_preparar_creapar(db):
    resumo = creapar.preparar(db)
    db.commit()
    assert resumo["brafort_arquivada"] and resumo["cliente_criado"] and resumo["campanha_criada"]
    assert db.scalar(select(Cliente).where(Cliente.nome == "Brafort10")).ativo is False

    with no_cliente(db, resumo["cliente_id"]):
        v = config_sistema.valores(db)
        assert (v["empresa_nome"], v["acao_passar_para_time"]) == ("Creapar", True)
        assert "R$ 59" in v["campanha_oferta"]
        assert db.scalar(select(func.count()).select_from(Segmento)) == len(creapar.SEGMENTOS)
        lead = Lead(nome="x", telefone="+5519999990009", categoria="Barbearia")
        segmento = roteiros.segmento_por_palavras(db, "Barbearia")
        assert segmento.nome == "Beleza e estética"
        lead.segmento = segmento.nome
        etapas = roteiros.roteiro_do_lead(db, lead)["etapas"]
        assert etapas["atencao"].startswith("Aqui é Júlia, da Creapar")
        assert "{" not in "".join(etapas.values())
        campanha = db.scalar(select(Campanha))
        assert campanha.nome == creapar.NOME_CAMPANHA and campanha.status == "rascunho"
        assert len(campanha.mensagens) == 3 and len(campanha.followups) == 3
        assert "menos de R$ 2 por dia" in campanha.prompt_agente and "{" not in campanha.prompt_agente

    de_novo = creapar.preparar(db)
    db.commit()
    assert not (de_novo["brafort_arquivada"] or de_novo["cliente_criado"] or de_novo["campanha_criada"])
    with no_cliente(db, resumo["cliente_id"]):
        assert db.scalar(select(func.count()).select_from(Campanha)) == 1
        assert db.scalar(select(func.count()).select_from(Segmento)) == len(creapar.SEGMENTOS)
