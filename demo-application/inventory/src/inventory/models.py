from sqlalchemy import String, Integer, ForeignKey, CheckConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Product(Base):
    __tablename__ = "products"

    sku: Mapped[str] = mapped_column(String(100), primary_key=True, nullable=False)

    name: Mapped[str] = mapped_column(String(200), primary_key=False)


class Stock(Base):
    __tablename__ = "stock"

    sku: Mapped[str] = mapped_column(
        ForeignKey("products.sku"), primary_key=True, nullable=False
    )

    quantity: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    __table_args__ = (CheckConstraint(quantity >= 0, name="quantity_non_negative"),)
