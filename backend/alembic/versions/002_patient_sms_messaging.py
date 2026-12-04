"""patient_sms_messaging

Revision ID: 002_patient_sms_messaging
Revises: 001_initial_ecg_session
Create Date: 2026-11-27 11:15:00.000000

Non-destructive additive migration for bidirectional SMS communication:
- Adds optional `phone_number` to `patients` (preserving all existing patient rows)
- Adds optional `sim_phone_number` to `devices` (preserving all existing devices)
- Creates `patient_messages` table if absent
Supports both PostgreSQL (Neon) and SQLite.
"""
from typing import Sequence, Union
from alembic import context, op
import sqlalchemy as sa


revision: str = '002_patient_sms_messaging'
down_revision: Union[str, None] = '001_initial_ecg_session'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if context.is_offline_mode():
        existing_tables = {'patients', 'devices'}
        patient_cols = set()
        patient_indexes = set()
        device_cols = set()
        device_indexes = set()
    else:
        bind = op.get_bind()
        inspector = sa.inspect(bind)
        existing_tables = set(inspector.get_table_names())
        patient_cols = {c['name'] for c in inspector.get_columns('patients')} if 'patients' in existing_tables else set()
        patient_indexes = {ix['name'] for ix in inspector.get_indexes('patients')} if 'patients' in existing_tables else set()
        device_cols = {c['name'] for c in inspector.get_columns('devices')} if 'devices' in existing_tables else set()
        device_indexes = {ix['name'] for ix in inspector.get_indexes('devices')} if 'devices' in existing_tables else set()

    # 1. Add phone_number & verification columns to existing patients table (if missing)
    if 'patients' in existing_tables:
        if 'phone_number' not in patient_cols:
            op.add_column('patients', sa.Column('phone_number', sa.String(length=32), nullable=True))
        if 'ix_patients_phone_number' not in patient_indexes:
            op.create_index('ix_patients_phone_number', 'patients', ['phone_number'], unique=False)
        if 'phone_verified' not in patient_cols:
            op.add_column('patients', sa.Column('phone_verified', sa.Boolean(), nullable=False, server_default=sa.false()))
        if 'phone_verified_at' not in patient_cols:
            op.add_column('patients', sa.Column('phone_verified_at', sa.DateTime(timezone=True), nullable=True))
        if 'phone_verified_by' not in patient_cols:
            op.add_column('patients', sa.Column('phone_verified_by', sa.String(length=64), nullable=True))
        if 'phone_verification_method' not in patient_cols:
            op.add_column('patients', sa.Column('phone_verification_method', sa.String(length=64), nullable=True))
        if 'phone_verification_code_hash' not in patient_cols:
            op.add_column('patients', sa.Column('phone_verification_code_hash', sa.String(length=128), nullable=True))
        if 'phone_verification_requested_at' not in patient_cols:
            op.add_column('patients', sa.Column('phone_verification_requested_at', sa.DateTime(timezone=True), nullable=True))
        if 'phone_verification_expires_at' not in patient_cols:
            op.add_column('patients', sa.Column('phone_verification_expires_at', sa.DateTime(timezone=True), nullable=True))

    # 2. Add sim_phone_number & 1-to-1 patient assignment unique index on devices table
    if 'devices' in existing_tables:
        if 'sim_phone_number' not in device_cols:
            op.add_column('devices', sa.Column('sim_phone_number', sa.String(length=32), nullable=True))
        if 'uq_devices_single_patient_assignment' not in device_indexes:
            op.create_index(
                'uq_devices_single_patient_assignment',
                'devices',
                ['patient_id'],
                unique=True,
                sqlite_where=sa.text('patient_id IS NOT NULL'),
                postgresql_where=sa.text('patient_id IS NOT NULL'),
            )

    # 3. Create prescriptions table if missing (in case DB transitioned directly without create_all)
    if 'prescriptions' not in existing_tables:
        op.create_table(
            'prescriptions',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('patient_id', sa.Integer(), sa.ForeignKey('patients.id', ondelete='CASCADE'), nullable=False),
            sa.Column('device_id', sa.Integer(), sa.ForeignKey('devices.id', ondelete='SET NULL'), nullable=True),
            sa.Column('doctor_id', sa.Integer(), sa.ForeignKey('doctor_users.id', ondelete='SET NULL'), nullable=True),
            sa.Column('assessment', sa.String(length=255), nullable=False),
            sa.Column('medication', sa.String(length=255), nullable=False),
            sa.Column('dosage', sa.String(length=128), nullable=False),
            sa.Column('frequency', sa.String(length=128), nullable=False),
            sa.Column('duration', sa.String(length=128), nullable=False),
            sa.Column('instructions', sa.Text(), nullable=True),
            sa.Column('follow_up_date', sa.String(length=64), nullable=True),
            sa.Column('status', sa.String(length=32), nullable=False, server_default='Pending'),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
            sa.Column('delivered_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('acknowledged_at', sa.DateTime(timezone=True), nullable=True),
        )

    # 4. Create patient_messages table (additive, non-destructive)
    if 'patient_messages' not in existing_tables:
        op.create_table(
            'patient_messages',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('message_uid', sa.String(length=64), nullable=False, unique=True),
            sa.Column('patient_id', sa.Integer(), sa.ForeignKey('patients.id', ondelete='CASCADE'), nullable=False),
            sa.Column('device_id', sa.Integer(), sa.ForeignKey('devices.id', ondelete='SET NULL'), nullable=True),
            sa.Column('doctor_id', sa.Integer(), sa.ForeignKey('doctor_users.id', ondelete='SET NULL'), nullable=True),
            sa.Column('reviewed_by_doctor_id', sa.Integer(), sa.ForeignKey('doctor_users.id', ondelete='SET NULL'), nullable=True),
            sa.Column('direction', sa.String(length=16), nullable=False),
            sa.Column('body', sa.Text(), nullable=False),
            sa.Column('sender_name', sa.String(length=128), nullable=True),
            sa.Column('sender_phone', sa.String(length=32), nullable=True),
            sa.Column('raw_sender_phone', sa.String(length=64), nullable=True),
            sa.Column('recipient_name', sa.String(length=128), nullable=True),
            sa.Column('recipient_phone', sa.String(length=32), nullable=True),
            sa.Column('status', sa.String(length=32), nullable=False, server_default='PENDING'),
            sa.Column('sms_reference', sa.String(length=128), nullable=True),
            sa.Column('delivery_confirmed', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('device_acknowledged', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('retry_count', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('lease_expires_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('lease_token', sa.String(length=64), nullable=True),
            sa.Column('error_code', sa.String(length=64), nullable=True),
            sa.Column('error_message', sa.Text(), nullable=True),
            sa.Column('idempotency_key', sa.String(length=128), nullable=True),
            sa.Column('external_message_id', sa.String(length=128), nullable=True),
            sa.Column('sender_phone_matches_patient', sa.Boolean(), nullable=True),
            sa.Column('retrieved_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('device_acknowledged_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('sent_to_modem_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('network_accepted_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('delivered_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('failed_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('received_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
            sa.UniqueConstraint('device_id', 'direction', 'idempotency_key', name='uq_msg_device_dir_idemp'),
            sa.UniqueConstraint('patient_id', 'direction', 'idempotency_key', name='uq_msg_patient_dir_idemp'),
        )
        op.create_index('ix_patient_messages_message_uid', 'patient_messages', ['message_uid'], unique=True)
        op.create_index('ix_patient_messages_patient_id', 'patient_messages', ['patient_id'], unique=False)
        op.create_index('ix_patient_messages_device_id', 'patient_messages', ['device_id'], unique=False)
        op.create_index('ix_patient_messages_direction', 'patient_messages', ['direction'], unique=False)
        op.create_index('ix_patient_messages_status', 'patient_messages', ['status'], unique=False)
        op.create_index('ix_patient_messages_sms_reference', 'patient_messages', ['sms_reference'], unique=False)
        op.create_index('ix_patient_messages_idempotency_key', 'patient_messages', ['idempotency_key'], unique=False)
        op.create_index('ix_patient_messages_external_message_id', 'patient_messages', ['external_message_id'], unique=False)
        op.create_index('ix_patient_messages_lease_expires_at', 'patient_messages', ['lease_expires_at'], unique=False)


def downgrade() -> None:
    # Safe additive rollback of messaging additions only; preserves core clinical tables.
    if context.is_offline_mode():
        existing_tables = {'patient_messages', 'devices', 'patients'}
        device_cols = {'sim_phone_number'}
        device_indexes = {'uq_devices_single_patient_assignment'}
        patient_cols = {
            'phone_number',
            'phone_verified',
            'phone_verified_at',
            'phone_verified_by',
            'phone_verification_method',
            'phone_verification_code_hash',
            'phone_verification_requested_at',
            'phone_verification_expires_at',
        }
    else:
        bind = op.get_bind()
        inspector = sa.inspect(bind)
        existing_tables = set(inspector.get_table_names())
        device_cols = {c['name'] for c in inspector.get_columns('devices')} if 'devices' in existing_tables else set()
        device_indexes = {ix['name'] for ix in inspector.get_indexes('devices')} if 'devices' in existing_tables else set()
        patient_cols = {c['name'] for c in inspector.get_columns('patients')} if 'patients' in existing_tables else set()

    if 'patient_messages' in existing_tables:
        op.drop_table('patient_messages')
    if 'devices' in existing_tables:
        if 'uq_devices_single_patient_assignment' in device_indexes:
            op.drop_index('uq_devices_single_patient_assignment', table_name='devices')
        if 'sim_phone_number' in device_cols:
            op.drop_column('devices', 'sim_phone_number')
    if 'patients' in existing_tables:
        for col_name in (
            'phone_verification_expires_at',
            'phone_verification_requested_at',
            'phone_verification_code_hash',
            'phone_verification_method',
            'phone_verified_by',
            'phone_verified_at',
            'phone_verified',
        ):
            if col_name in patient_cols:
                op.drop_column('patients', col_name)
        if 'phone_number' in patient_cols:
            op.drop_index('ix_patients_phone_number', table_name='patients')
            op.drop_column('patients', 'phone_number')
