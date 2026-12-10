import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError

from erp_migration_validator import extractor, generator
from erp_migration_validator.generator import database_url

SALES_URL, SALES_TOKEN = "http://127.0.0.1:8000", "demo-token"


@pytest.fixture
def fresh_staging():
    """The default ERP data and a clean copy of the matching sales API data in staging."""
    engine = create_engine(database_url())
    try:
        engine.connect().close()
        generator.load(generator.generate(generator.GeneratorConfig()))  # what the API serves
        return extractor.extract(SALES_URL, SALES_TOKEN, engine, seed=42)
    except (OperationalError, extractor.ExtractionError, httpx.HTTPError) as error:
        pytest.skip(f"the sales API or MySQL is not reachable: {error}")
