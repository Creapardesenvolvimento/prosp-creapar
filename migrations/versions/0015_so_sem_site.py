"""buscas e plano de buscas podem descartar empresas que já têm site

Revision ID: 0015
Revises: 0014
"""
from alembic import op
import sqlalchemy as sa

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

TABELAS = ["buscas", "plano_buscas"]


def upgrade() -> None:
    for tabela in TABELAS:
        with op.batch_alter_table(tabela) as batch:
            batch.add_column(sa.Column("so_sem_site", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    for tabela in TABELAS:
        with op.batch_alter_table(tabela) as batch:
            batch.drop_column("so_sem_site")
