from sqlalchemy import Column, BigInteger, Integer, String, Boolean, ForeignKey
from app.database import Base


class Outcome(Base):
    __tablename__ = "outcomes"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    primaryid = Column(BigInteger, ForeignKey("demographics.primaryid"), nullable=False)
    caseid = Column(BigInteger, nullable=False)
    outc_cod = Column(String(10), nullable=False)
    severity_score = Column(Integer, nullable=False)
    source_quarter = Column(String(20), nullable=False)
    is_superseded = Column(Boolean, server_default="false", nullable=False, default=False)
