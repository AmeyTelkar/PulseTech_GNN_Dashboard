import uuid
from sqlalchemy import Column, String, Integer, Boolean, Text, DateTime, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID, JSONB, ARRAY
from app.database import Base


class UploadSession(Base):
    __tablename__ = "upload_sessions"

    session_id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    quarter = Column(String(30), nullable=False)
    year = Column(Integer, nullable=False)
    files_uploaded = Column(ARRAY(Text), nullable=False)
    status = Column(String(20), default="pending")
    row_stats = Column(JSONB)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class LoadedQuarter(Base):
    __tablename__ = "loaded_quarters"

    quarter = Column(String(6), primary_key=True)
    year = Column(Integer, nullable=False)
    quarter_num = Column(Integer, nullable=False)
    quarter_label = Column(String(30), nullable=False)
    pediatric_rows = Column(Integer)
    drug_rows = Column(Integer)
    reaction_rows = Column(Integer)
    signal_count = Column(Integer, server_default="0", default=0)
    gnn_trained = Column(Boolean, server_default="false", default=False)
    superseded_rows = Column(Integer, server_default="0", default=0)
    loaded_at = Column(DateTime(timezone=True), server_default=func.now())
    session_id = Column(UUID(as_uuid=True), ForeignKey("upload_sessions.session_id"))
