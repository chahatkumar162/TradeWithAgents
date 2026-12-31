from sqlalchemy import select

from app.db.session import get_session_factory
from app.models.market_data_source import MarketDataSource

PROVIDERS = [
    {
        "provider_code": "DHAN",
        "display_name": "Dhan",
        "provider_type": "BROKER",
        "market": "INDIA",
        "capabilities": ["OHLCV", "QUOTES", "OPTIONS"],
        "priority": 1,
    },
    {
        "provider_code": "ZERODHA",
        "display_name": "Zerodha Kite",
        "provider_type": "BROKER",
        "market": "INDIA",
        "capabilities": ["OHLCV", "QUOTES", "OPTIONS"],
        "priority": 2,
    },
    {
        "provider_code": "NSE",
        "display_name": "National Stock Exchange",
        "provider_type": "EXCHANGE",
        "market": "INDIA",
        "capabilities": ["OHLCV", "OPTIONS", "MARKET_REPORTS"],
        "priority": 3,
    },
    {
        "provider_code": "BSE",
        "display_name": "Bombay Stock Exchange",
        "provider_type": "EXCHANGE",
        "market": "INDIA",
        "capabilities": ["OHLCV", "QUOTES"],
        "priority": 4,
    },
    {
        "provider_code": "GLOBAL_NEWS",
        "display_name": "Global News Provider",
        "provider_type": "NEWS",
        "market": "GLOBAL",
        "capabilities": ["NEWS", "SENTIMENT"],
        "priority": 1,
    },
]


def seed_market_data_sources() -> None:
    SessionLocal = get_session_factory()

    with SessionLocal() as session:
        for provider in PROVIDERS:
            existing = session.execute(
                select(MarketDataSource).where(
                    MarketDataSource.provider_code
                    == provider["provider_code"]
                )
            ).scalar_one_or_none()

            if existing is None:
                session.add(MarketDataSource(**provider))
                print(f"Created: {provider['provider_code']}")
            else:
                print(f"Already exists: {provider['provider_code']}")

        session.commit()

    print("Provider seeding completed.")


if __name__ == "__main__":
    seed_market_data_sources()
