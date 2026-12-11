from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Integer, LargeBinary, String, Text, TypeDecorator, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from app.config import settings
from app.security import decrypt, encrypt

engine = create_engine(f"sqlite:///{settings.db_path}")
Session = sessionmaker(engine, expire_on_commit=False)


class EncryptedText(TypeDecorator):
    """Text encrypted with Fernet on write and decrypted on read, so plaintext PHI never reaches the database."""

    impl = LargeBinary
    cache_ok = True

    def process_bind_param(self, value, _dialect):
        return encrypt(value)

    def process_result_value(self, value, _dialect):
        return decrypt(value)


class Base(DeclarativeBase):
    pass


class Transaction(Base):
    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    transaction_type: Mapped[str] = mapped_column(String(16))  # '270/271' or '276/277'
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    run_by: Mapped[str] = mapped_column(String(128), default=lambda: settings.app_username)
    http_status: Mapped[int | None] = mapped_column(Integer)
    success: Mapped[bool] = mapped_column(Boolean)
    error_message: Mapped[str | None] = mapped_column(Text)  # never contains PHI
    patient_name: Mapped[str] = mapped_column("patient_name_enc", EncryptedText)
    member_id: Mapped[str] = mapped_column("member_id_enc", EncryptedText)
    raw_response: Mapped[str | None] = mapped_column("raw_response_enc", EncryptedText)


def init_db() -> None:
    Base.metadata.create_all(engine)


def save_transaction(transaction_type: str, **fields) -> int:
    tx = Transaction(transaction_type=transaction_type, **fields)
    with Session.begin() as session:
        session.add(tx)
    return tx.id
