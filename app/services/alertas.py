"""Avisos no WhatsApp de notificações quando um número de prospecção sai do rodízio.

Com muitos chips, ninguém fica olhando o painel o dia todo: o aviso chega uma vez por número,
motivo e dia. Falha ao avisar nunca atrapalha quem chamou.
"""

import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.config import get_settings
from app.integrations.evolution import EvolutionError
from app.models import WhatsappNumber
from app.services import config_sistema

logger = logging.getLogger(__name__)


def mensagem_chip(numero: WhatsappNumber, situacao: str) -> str:
    linhas = [f"⚠️ *Número fora do rodízio*: {numero.nome_exibicao}"]
    if numero.telefone:
        linhas.append(f"Telefone: {numero.telefone}")
    linhas.append(f"Motivo: {situacao}")
    return "\n".join(linhas)


def avisar_chip(db: Session, numero: WhatsappNumber, tipo: str, situacao: str, agora: datetime | None = None) -> bool:
    """tipo agrupa o aviso (desconectado, pausado…); situacao é o texto para quem lê. Retorna True se avisou."""
    from app.services.agenda import enviar_whatsapp
    from app.services.idempotency import register_event

    v = config_sistema.valores(db)
    telefone = v["notificar_telefone"]
    if not (v["alertar_chips"] and telefone):
        return False
    agora = agora or datetime.now(timezone.utc)
    hoje = agora.astimezone(ZoneInfo(get_settings().timezone)).date().isoformat()
    try:
        with db.begin_nested():
            if not register_event(db, "alerta-chip", f"{numero.id}:{tipo}:{hoje}"):
                return False
            if enviar_whatsapp(db, telefone, mensagem_chip(numero, situacao), "alerta-chip", numero_id=numero.id) is None:
                raise EvolutionError(None, "nenhum número conectado")  # desfaz o registro: tenta de novo na próxima
    except EvolutionError as exc:
        logger.warning("não consegui avisar sobre o número", extra={"numero_id": numero.id, "erro": str(exc)})
        return False
    return True


def mensagem_lead_para_time(lead) -> str:
    topou = (lead.handoff_motivo or "").upper().startswith("TOPOU")
    linhas = [f"{'🔥 *Lead topou*' if topou else '🙋 *Lead para o time*'}: {lead.nome}"]
    if lead.categoria or lead.cidade:
        linhas.append(" · ".join(p for p in (lead.categoria, lead.cidade) if p))
    linhas.append(f"WhatsApp: {lead.telefone}")
    if lead.handoff_motivo:
        linhas.append(f"Motivo: {lead.handoff_motivo}")
    linhas.append("A IA parou de responder: continue a conversa pelo número que falou com ele.")
    return "\n".join(linhas)


def avisar_lead_para_time(db: Session, lead) -> bool:
    """A IA passou o lead para o time: avisa o WhatsApp de notificações (uma vez por passagem). True se avisou."""
    from app.services.agenda import enviar_whatsapp
    from app.services.idempotency import register_event

    telefone = config_sistema.valores(db)["notificar_telefone"]
    if not telefone or lead.ia_ativa:
        return False
    chave = f"{lead.id}:{(lead.handoff_motivo or '')[:80]}"
    with db.begin_nested():
        if not register_event(db, "lead-para-time", chave):
            return False
        if enviar_whatsapp(db, telefone, mensagem_lead_para_time(lead), "lead-para-time", lead_id=lead.id) is None:
            raise EvolutionError(None, "nenhum número conectado")  # desfaz o registro e a tarefa tenta de novo
    return True
