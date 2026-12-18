"""Comandos de administração. Uso: python -m app.cli create-user email@creapar.com "Nome" """

import argparse
import getpass
import sys

from sqlalchemy import select

from app.db import SessionLocal
from app.models import User
from app.security import hash_password


def create_user(email: str, nome: str) -> int:
    email = email.strip().lower()
    senha = getpass.getpass("Senha: ")
    if len(senha) < 10:
        print("A senha precisa ter pelo menos 10 caracteres.")
        return 1
    if senha != getpass.getpass("Repita a senha: "):
        print("As senhas não conferem.")
        return 1
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        if user:
            user.nome, user.senha_hash, user.ativo = nome, hash_password(senha), True
            print(f"Senha de {email} atualizada.")
        else:
            db.add(User(email=email, nome=nome, senha_hash=hash_password(senha)))
            print(f"Usuário {email} criado.")
        db.commit()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("create-user", help="cria um usuário do painel ou redefine a senha")
    p.add_argument("email")
    p.add_argument("nome")
    sub.add_parser("preparar-creapar", help="arquiva a Brafort10 e monta a Creapar (sites BairroWeb)")
    args = parser.parse_args()
    if args.command == "create-user":
        return create_user(args.email, args.nome)
    if args.command == "preparar-creapar":
        return preparar_creapar()
    return 1


def preparar_creapar() -> int:
    from app.services import creapar

    with SessionLocal() as db:
        resumo = creapar.preparar(db)
        db.commit()
    if resumo["brafort_arquivada"]:
        print("Brafort10 arquivada: campanhas pausadas, dados guardados.")
    print(f"Creapar {'criada' if resumo['cliente_criado'] else 'atualizada'} (cliente {resumo['cliente_id']}).")
    print(f"{resumo['segmentos']} tipos de serviço com roteiro.")
    for nome in creapar.CAMPANHAS:
        print(f"Campanha \"{nome}\" {'criada' if nome in resumo['campanhas_criadas'] else 'atualizada'}.")
    sem_link = [s for s, link in creapar.LINKS_MODELO.items() if not link]
    if sem_link:
        print(f"Sem link de modelo ({', '.join(sem_link)}): quando o lead quiser ver, a IA passa para você.")
    print("Falta no painel: conectar o número, preencher o WhatsApp de notificações e montar o plano de buscas.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
