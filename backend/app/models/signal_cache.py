from sqlalchemy import Column, BigInteger, String, Text, Numeric, Integer, Boolean, DateTime, func, UniqueConstraint, Index
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from app.database import Base


class SignalCache(Base):
    __tablename__ = "signal_cache"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    drugname_normalized = Column(Text, nullable=False, index=True)
    pt_term = Column(Text, nullable=False, index=True)
    age_group = Column(String(20), nullable=False, index=True)
    n11 = Column(Integer, nullable=False)
    n1x = Column(Integer, nullable=False)
    nx1 = Column(Integer, nullable=False)
    nxx = Column(Integer, nullable=False)
    n10 = Column(Integer)
    n01 = Column(Integer)
    n00 = Column(Integer)
    prr = Column(Numeric)
    prr_ci_lower = Column(Numeric)
    prr_chi2 = Column(Numeric)
    ror = Column(Numeric)
    ror_ci_lower = Column(Numeric)
    ror_ci_upper = Column(Numeric)
    ic = Column(Numeric)
    ic025 = Column(Numeric)
    ebgm = Column(Numeric)
    eb05 = Column(Numeric)
    is_signal = Column(Boolean, server_default="false", default=False)
    computed_at = Column(DateTime(timezone=True), server_default=func.now())
    source_quarters = Column(ARRAY(Text), nullable=False)
    quarter_filter = Column(String(50), server_default="ALL", nullable=False, default="ALL")

    __table_args__ = (
        UniqueConstraint("drugname_normalized", "pt_term", "age_group", "quarter_filter",
                         name="uix_signal_drug_adr_age_qf"),
    )


class GnnCheckpoint(Base):
    __tablename__ = "gnn_checkpoints"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    age_group = Column(String(15), nullable=False)
    val_auc = Column(Numeric)
    test_auc = Column(Numeric)
    epochs = Column(Integer)
    n_drugs = Column(Integer)
    n_adrs = Column(Integer)
    n_edges = Column(Integer)
    checkpoint_path = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class ApiResponseCache(Base):
    __tablename__ = "api_response_cache"

    cache_key = Column(Text, primary_key=True)
    payload = Column(JSONB, nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class DrugNormCache(Base):
    __tablename__ = "drug_norm_cache"

    drugname_original_lower = Column(Text, primary_key=True)
    drugname_normalized = Column(Text)
    rxcui = Column(String(20))
    lookup_source = Column(String(20))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
