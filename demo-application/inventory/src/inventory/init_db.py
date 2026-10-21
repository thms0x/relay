import asyncio

from sqlalchemy.dialects.postgresql import insert

from .database import engine
from .models import Base, Product, Stock

async def initialize_database():
    async with engine.begin() as connection:

        await connection.run_sync(
            Base.metadata.create_all
        )

        await connection.execute(
            insert(Product)
             .values([
                {
                    "sku": "keyboard",
                    "name": "Mechanical Keyboard",
                },
                {
                    "sku": "mouse",
                    "name": "Wireless Mouse",
                },
            ])
            .on_conflict_do_nothing(
                index_elements=["sku"]
            )
        )

        await connection.execute(
            insert(Stock)
            .values([
                {
                    "sku": "keyboard",
                    "quantity": 10,
                },
                {
                    "sku": "mouse",
                    "quantity": 20,
                },
            ])
            .on_conflict_do_nothing(
                index_elements=["sku"]
            )
        )

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(initialize_database())
