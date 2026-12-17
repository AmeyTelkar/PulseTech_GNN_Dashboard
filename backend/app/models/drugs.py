from sqlalchemy import Column, BigInteger, Integer, String, Text, Boolean, ForeignKey
from app.database import Base


class Drug(Base):
    __tablename__ = "drugs"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    primaryid = Column(BigInteger, ForeignKey("demographics.primaryid"), nullable=False, index=True)
    caseid = Column(BigInteger, nullable=False)
    drug_seq = Column(Integer, nullable=False)
    role_cod = Column(String(10), index=True)
    drugname_original = Column(Text)
    drugname_normalized = Column(Text, index=True)
    rxcui = Column(String(50))
    route = Column(String(100))
    dose_amt = Column(String(100))
    dose_unit = Column(String(50))
    dose_form = Column(String(100))
    dose_freq = Column(String(50))
    dechal = Column(String(10))
    rechal = Column(String(10))
    source_quarter = Column(String(20), nullable=False)
    is_superseded = Column(Boolean, server_default="false", nullable=False, default=False)
