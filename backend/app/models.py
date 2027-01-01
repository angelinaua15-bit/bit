import uuid
from datetime import UTC, datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


def pk():
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def fk(target: str, nullable: bool = True, **kw):
    return mapped_column(UUID(as_uuid=True), ForeignKey(target, **kw), nullable=nullable, index=True)


def ts(nullable: bool = False, default=True):
    return mapped_column(DateTime(timezone=True), nullable=nullable, default=now if default and not nullable else None)


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = pk()
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(16))  # admin | analyst | auditor
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    totp_secret: Mapped[bytes | None] = mapped_column(LargeBinary)  # зашифровано
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = ts()
    last_login_at: Mapped[datetime | None] = ts(True)


class Session(Base):
    __tablename__ = "sessions"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = fk("users.id", False, ondelete="CASCADE")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = ts()
    expires_at: Mapped[datetime] = ts(default=False)
    revoked_at: Mapped[datetime | None] = ts(True)
    ip: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(300))


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = ts()
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    actor: Mapped[str] = mapped_column(String(254))
    action: Mapped[str] = mapped_column(String(64), index=True)
    object_type: Mapped[str | None] = mapped_column(String(32))
    object_id: Mapped[str | None] = mapped_column(String(128))
    details: Mapped[dict] = mapped_column(JSONB, default=dict)
    ip: Mapped[str | None] = mapped_column(String(64))
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))
    __table_args__ = (Index("ix_audit_object", "object_type", "object_id"),)


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[bytes] = mapped_column(LargeBinary)  # зашифровано
    updated_at: Mapped[datetime] = ts()
    updated_by: Mapped[uuid.UUID | None] = fk("users.id")


class Lookup(Base):
    """Історія досліджень: що шукали, звідки прийшли дані, що показав підсумок."""

    __tablename__ = "lookups"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = fk("users.id", False)
    kind: Mapped[str] = mapped_column(String(16))
    query: Mapped[str] = mapped_column(String(128), index=True)
    network: Mapped[str] = mapped_column(String(16))
    source: Mapped[str] = mapped_column(String(32))
    summary: Mapped[dict] = mapped_column(JSONB, default=dict)
    note: Mapped[str | None] = mapped_column(Text)
    saved: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = ts()


class AddressScan(Base):
    """Результат сканування адреси власним вузлом Bitcoin Core."""

    __tablename__ = "address_scans"
    id: Mapped[uuid.UUID] = pk()
    address: Mapped[str] = mapped_column(String(100), index=True)
    network: Mapped[str] = mapped_column(String(16))
    height: Mapped[int] = mapped_column(Integer)
    has_history: Mapped[bool] = mapped_column(Boolean)
    data: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = ts()


class BalanceSnapshot(Base):
    __tablename__ = "balance_snapshots"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    asset_id: Mapped[uuid.UUID] = fk("assets.id", False, ondelete="CASCADE")
    at: Mapped[datetime] = ts()
    height: Mapped[int | None] = mapped_column(Integer)
    confirmed: Mapped[int] = mapped_column(BigInteger)
    unconfirmed: Mapped[int] = mapped_column(BigInteger, default=0)
    utxo_count: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(32))


class Client(Base):
    __tablename__ = "clients"
    id: Mapped[uuid.UUID] = pk()
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(254))
    reference: Mapped[str | None] = mapped_column(String(100))
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID] = fk("users.id", False)
    created_at: Mapped[datetime] = ts()


class Case(Base):
    __tablename__ = "cases"
    id: Mapped[uuid.UUID] = pk()
    number: Mapped[str] = mapped_column(String(32), unique=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    client_id: Mapped[uuid.UUID | None] = fk("clients.id")
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | closed
    read_only: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[uuid.UUID] = fk("users.id", False)
    created_at: Mapped[datetime] = ts()


class Evidence(Base):
    __tablename__ = "evidence"
    id: Mapped[uuid.UUID] = pk()
    case_id: Mapped[uuid.UUID | None] = fk("cases.id")
    client_id: Mapped[uuid.UUID | None] = fk("clients.id")
    purpose: Mapped[str] = mapped_column(String(16), default="evidence")  # evidence | document
    name: Mapped[str] = mapped_column(String(300))
    size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    expected_sha256: Mapped[str | None] = mapped_column(String(64))
    origin: Mapped[str] = mapped_column(String(16))  # upload | inbox
    origin_path: Mapped[str | None] = mapped_column(Text)
    origin_mtime: Mapped[datetime | None] = ts(True)
    path: Mapped[str] = mapped_column(Text)
    wrapped_key: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | analyzed | failed
    kind: Mapped[str | None] = mapped_column(String(48), index=True)
    is_wallet: Mapped[bool] = mapped_column(Boolean, default=False)
    analysis: Mapped[dict | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    verified_at: Mapped[datetime | None] = ts(True)
    verified_ok: Mapped[bool | None] = mapped_column(Boolean)
    created_by: Mapped[uuid.UUID] = fk("users.id", False)
    created_at: Mapped[datetime] = ts()


class Authorization(Base):
    """Підстава, з якої клієнт має право працювати з активами."""

    __tablename__ = "authorizations"
    id: Mapped[uuid.UUID] = pk()
    client_id: Mapped[uuid.UUID] = fk("clients.id", False)
    case_id: Mapped[uuid.UUID | None] = fk("cases.id")
    basis: Mapped[str] = mapped_column(String(24))  # owner | heir | court_order | power_of_attorney | corporate
    scope: Mapped[str] = mapped_column(Text)
    document_id: Mapped[uuid.UUID | None] = fk("evidence.id")
    valid_until: Mapped[datetime | None] = ts(True)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | verified | rejected | revoked
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[uuid.UUID | None] = fk("users.id")
    reviewed_at: Mapped[datetime | None] = ts(True)
    created_by: Mapped[uuid.UUID] = fk("users.id", False)
    created_at: Mapped[datetime] = ts()


class RecoveryRecord(Base):
    __tablename__ = "recovery_records"
    id: Mapped[uuid.UUID] = pk()
    case_id: Mapped[uuid.UUID] = fk("cases.id", False)
    evidence_id: Mapped[uuid.UUID | None] = fk("evidence.id")
    step: Mapped[str] = mapped_column(String(32))
    summary: Mapped[str] = mapped_column(Text)
    outcome: Mapped[str] = mapped_column(String(16))  # planned | success | failed | info
    created_by: Mapped[uuid.UUID] = fk("users.id", False)
    created_at: Mapped[datetime] = ts()


class Asset(Base):
    __tablename__ = "assets"
    id: Mapped[uuid.UUID] = pk()
    label: Mapped[str] = mapped_column(String(200))
    address: Mapped[str] = mapped_column(String(100), index=True)
    network: Mapped[str] = mapped_column(String(16))
    script_type: Mapped[str] = mapped_column(String(16))
    client_id: Mapped[uuid.UUID | None] = fk("clients.id")
    case_id: Mapped[uuid.UUID | None] = fk("cases.id")
    evidence_id: Mapped[uuid.UUID | None] = fk("evidence.id")
    notes: Mapped[str | None] = mapped_column(Text)
    monitor: Mapped[bool] = mapped_column(Boolean, default=True)
    ownership: Mapped[str] = mapped_column(String(16), default="unverified")  # unverified | verified
    ownership_pubkey: Mapped[str | None] = mapped_column(String(130))
    ownership_at: Mapped[datetime | None] = ts(True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[uuid.UUID] = fk("users.id", False)
    created_at: Mapped[datetime] = ts()
    __table_args__ = (Index("uq_asset_address", "address", "network", unique=True),)


class OwnershipProof(Base):
    __tablename__ = "ownership_proofs"
    id: Mapped[uuid.UUID] = pk()
    asset_id: Mapped[uuid.UUID] = fk("assets.id", False, ondelete="CASCADE")
    message: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = ts(default=False)
    status: Mapped[str] = mapped_column(String(16), default="issued")  # issued | verified | failed
    signature: Mapped[str | None] = mapped_column(Text)
    method: Mapped[str | None] = mapped_column(String(32))
    detail: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID] = fk("users.id", False)
    created_at: Mapped[datetime] = ts()
    verified_at: Mapped[datetime | None] = ts(True)


class TxDraft(Base):
    __tablename__ = "tx_drafts"
    id: Mapped[uuid.UUID] = pk()
    asset_id: Mapped[uuid.UUID] = fk("assets.id", False)
    authorization_id: Mapped[uuid.UUID | None] = fk("authorizations.id")
    network: Mapped[str] = mapped_column(String(16))
    # draft -> approved -> signed -> broadcast -> confirmed; rejected з draft/approved/signed
    status: Mapped[str] = mapped_column(String(16), default="draft", index=True)
    destination: Mapped[str] = mapped_column(String(100))
    amount: Mapped[int] = mapped_column(BigInteger)
    fee: Mapped[int] = mapped_column(BigInteger)
    fee_rate: Mapped[float] = mapped_column(Float)
    vsize: Mapped[int] = mapped_column(Integer)
    change: Mapped[int] = mapped_column(BigInteger, default=0)
    inputs: Mapped[list] = mapped_column(JSONB)
    purpose: Mapped[str] = mapped_column(Text)
    psbt: Mapped[str] = mapped_column(Text)
    signed_tx: Mapped[str | None] = mapped_column(Text)
    txid: Mapped[str | None] = mapped_column(String(64))
    block_height: Mapped[int | None] = mapped_column(Integer)
    approved_by: Mapped[uuid.UUID | None] = fk("users.id")
    approved_at: Mapped[datetime | None] = ts(True)
    signed_at: Mapped[datetime | None] = ts(True)
    broadcast_by: Mapped[uuid.UUID | None] = fk("users.id")
    broadcast_at: Mapped[datetime | None] = ts(True)
    reject_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID] = fk("users.id", False)
    created_at: Mapped[datetime] = ts()


class AiConversation(Base):
    __tablename__ = "ai_conversations"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = fk("users.id", False)
    title: Mapped[str] = mapped_column(String(200))
    subject_kind: Mapped[str | None] = mapped_column(String(16))
    subject_ref: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = ts()


class AiMessage(Base):
    __tablename__ = "ai_messages"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    conversation_id: Mapped[uuid.UUID] = fk("ai_conversations.id", False, ondelete="CASCADE")
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    data: Mapped[dict | None] = mapped_column(JSONB)
    model: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = ts()


class Report(Base):
    __tablename__ = "reports"
    id: Mapped[uuid.UUID] = pk()
    title: Mapped[str] = mapped_column(String(250))
    kind: Mapped[str] = mapped_column(String(16))
    subject: Mapped[str] = mapped_column(String(128))
    content: Mapped[dict] = mapped_column(JSONB)
    sha256: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[uuid.UUID] = fk("users.id", False)
    created_at: Mapped[datetime] = ts()


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[uuid.UUID] = pk()
    kind: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)  # queued | running | done | failed
    error: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict | None] = mapped_column(JSONB)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[uuid.UUID | None] = fk("users.id")
    created_at: Mapped[datetime] = ts()
    started_at: Mapped[datetime | None] = ts(True)
    finished_at: Mapped[datetime | None] = ts(True)
