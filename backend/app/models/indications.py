from sqlalchemy import Column, BigInteger, Integer, String, Text, Boolean, ForeignKey
from app.database import Base


class Indication(Base):
    __tablename__ = "indications"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    primaryid = Column(BigInteger, ForeignKey("demographics.primaryid"), nullable=False)
    caseid = Column(BigInteger, nullable=False)
    drug_seq = Column(Integer)
    indi_pt = Column(Text)
    source_quarter = Column(String(20), nullable=False)
    is_superseded = Column(Boolean, server_default="false", nullable=False, default=False)
