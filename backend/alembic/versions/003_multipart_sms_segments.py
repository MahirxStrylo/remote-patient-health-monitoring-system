"""multipart_sms_segments

Revision ID: 003_multipart_sms_segments
Revises: 002_patient_sms_messaging
Create Date: 2026-11-27 13:15:00.000000

Non-destructive additive migration for PDU concatenated multipart SMS segment tracking:
- Adds optional segment summary metadata columns to `patient_messages`
- Creates normalized `patient_message_segments` table
- Never deletes or rewrites historical single-part message rows
Supports both PostgreSQL (Neon) and SQLite.
"""
from typing import Sequence, Union
from alembic import context, op
import sqlalchemy as sa


revision: str = '003_multipart_sms_segments'
down_revision: Union[str, None] = '002_patient_sms_messaging'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if context.is_offline_mode():
        existing_tables = {'patient_messages'}
        msg_cols = set()
    else:
        bind = op.get_bind()
        inspector = sa.inspect(bind)
        existing_tables = set(inspector.get_table_names())
        msg_cols = {c['name'] for c in inspector.get_columns('patient_messages')} if 'patient_messages' in existing_tables else set()

    if 'patient_messages' in existing_tables:
        if 'sms_encoding' not in msg_cols:
            op.add_column('patient_messages', sa.Column('sms_encoding', sa.String(length=16), nullable=True))
        if 'concat_ref' not in msg_cols:
            op.add_column('patient_messages', sa.Column('concat_ref', sa.Integer(), nullable=True))
        if 'total_segments' not in msg_cols:
            op.add_column('patient_messages', sa.Column('total_segments', sa.Integer(), nullable=False, server_default='1'))
        if 'segments_accepted' not in msg_cols:
            op.add_column('patient_messages', sa.Column('segments_accepted', sa.Integer(), nullable=False, server_default='0'))
        if 'segments_delivered' not in msg_cols:
            op.add_column('patient_messages', sa.Column('segments_delivered', sa.Integer(), nullable=False, server_default='0'))

    if 'patient_message_segments' not in existing_tables:
        op.create_table(
            'patient_message_segments',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('message_id', sa.Integer(), sa.ForeignKey('patient_messages.id', ondelete='CASCADE'), nullable=False),
            sa.Column('segment_index', sa.Integer(), nullable=False),
            sa.Column('total_segments', sa.Integer(), nullable=False),
            sa.Column('encoding', sa.String(length=16), nullable=False),
            sa.Column('concat_ref', sa.Integer(), nullable=True),
            sa.Column('state', sa.String(length=32), nullable=False, server_default='UNSENT'),
            sa.Column('sms_reference', sa.String(length=32), nullable=True),
            sa.Column('delivery_confirmed', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('cds_status_code', sa.Integer(), nullable=True),
            sa.Column('cds_raw_timestamp', sa.String(length=48), nullable=True),
            sa.Column('retry_count', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('error_code', sa.String(length=64), nullable=True),
            sa.Column('error_message', sa.Text(), nullable=True),
            sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('delivered_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('failed_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
            sa.UniqueConstraint('message_id', 'segment_index', name='uq_msg_segment_idx'),
        )
        op.create_index('ix_patient_message_segments_message_id', 'patient_message_segments', ['message_id'], unique=False)
        op.create_index('ix_patient_message_segments_state', 'patient_message_segments', ['state'], unique=False)
        op.create_index('ix_patient_message_segments_sms_reference', 'patient_message_segments', ['sms_reference'], unique=False)


def downgrade() -> None:
    if context.is_offline_mode():
        existing_tables = {'patient_message_segments', 'patient_messages'}
        msg_cols = {
            'sms_encoding',
            'concat_ref',
            'total_segments',
            'segments_accepted',
            'segments_delivered',
        }
    else:
        bind = op.get_bind()
        inspector = sa.inspect(bind)
        existing_tables = set(inspector.get_table_names())
        msg_cols = {c['name'] for c in inspector.get_columns('patient_messages')} if 'patient_messages' in existing_tables else set()

    if 'patient_message_segments' in existing_tables:
        op.drop_table('patient_message_segments')

    if 'patient_messages' in existing_tables:
        for col_name in (
            'segments_delivered',
            'segments_accepted',
            'total_segments',
            'concat_ref',
            'sms_encoding',
        ):
            if col_name in msg_cols:
                op.drop_column('patient_messages', col_name)
