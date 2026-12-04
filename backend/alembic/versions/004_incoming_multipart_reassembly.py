"""incoming_multipart_reassembly

Revision ID: 004_incoming_multipart_reassembly
Revises: 003_multipart_sms_segments
Create Date: 2026-12-04 19:20:00.000000

Non-destructive additive migration for incoming concatenated SMS segment reassembly:
- Adds nullable `external_message_id` (VARCHAR(128), indexed) and `segment_body` (TEXT)
  to `patient_message_segments`.
- Leaves all historical outgoing and single-part incoming SMS rows untouched.
Supports both PostgreSQL (Neon) and SQLite.
"""
from typing import Sequence, Union
from alembic import context, op
import sqlalchemy as sa


revision: str = '004_incoming_multipart_reassembly'
down_revision: Union[str, None] = '003_multipart_sms_segments'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if context.is_offline_mode():
        existing_tables = {'patient_message_segments'}
        seg_cols = set()
        seg_indexes = set()
    else:
        bind = op.get_bind()
        inspector = sa.inspect(bind)
        existing_tables = set(inspector.get_table_names())
        seg_cols = (
            {c['name'] for c in inspector.get_columns('patient_message_segments')}
            if 'patient_message_segments' in existing_tables
            else set()
        )
        seg_indexes = (
            {ix['name'] for ix in inspector.get_indexes('patient_message_segments')}
            if 'patient_message_segments' in existing_tables
            else set()
        )

    if 'patient_message_segments' in existing_tables:
        if 'external_message_id' not in seg_cols:
            op.add_column(
                'patient_message_segments',
                sa.Column('external_message_id', sa.String(length=128), nullable=True),
            )
        if 'ix_patient_message_segments_external_message_id' not in seg_indexes:
            op.create_index(
                'ix_patient_message_segments_external_message_id',
                'patient_message_segments',
                ['external_message_id'],
                unique=False,
            )
        if 'segment_body' not in seg_cols:
            op.add_column(
                'patient_message_segments',
                sa.Column('segment_body', sa.Text(), nullable=True),
            )


def downgrade() -> None:
    if context.is_offline_mode():
        existing_tables = {'patient_message_segments'}
        seg_cols = {'external_message_id', 'segment_body'}
        seg_indexes = {'ix_patient_message_segments_external_message_id'}
    else:
        bind = op.get_bind()
        inspector = sa.inspect(bind)
        existing_tables = set(inspector.get_table_names())
        seg_cols = (
            {c['name'] for c in inspector.get_columns('patient_message_segments')}
            if 'patient_message_segments' in existing_tables
            else set()
        )
        seg_indexes = (
            {ix['name'] for ix in inspector.get_indexes('patient_message_segments')}
            if 'patient_message_segments' in existing_tables
            else set()
        )

    if 'patient_message_segments' in existing_tables:
        if 'ix_patient_message_segments_external_message_id' in seg_indexes:
            op.drop_index(
                'ix_patient_message_segments_external_message_id',
                table_name='patient_message_segments',
            )
        if 'segment_body' in seg_cols:
            op.drop_column('patient_message_segments', 'segment_body')
        if 'external_message_id' in seg_cols:
            op.drop_column('patient_message_segments', 'external_message_id')
