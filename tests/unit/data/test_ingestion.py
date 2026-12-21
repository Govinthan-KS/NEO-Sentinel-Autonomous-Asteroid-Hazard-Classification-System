from unittest.mock import MagicMock, patch
import pytest
from loguru import logger
from requests.exceptions import HTTPError

from asteroid_classifier.core.exceptions import DataIngestionError
from asteroid_classifier.data.ingestion import ingest_nasa_neo_data


@pytest.fixture
def custom_sink():
    class Sink:
        def __init__(self):
            self.messages = []

        def write(self, message):
            self.messages.append(message)

    sink = Sink()
    handler_id = logger.add(
        sink,
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {module} | {function} | {line} | {message}",
    )
    yield sink
    logger.remove(handler_id)


@patch("asteroid_classifier.data.ingestion.time.sleep")
@patch("asteroid_classifier.data.ingestion.requests.get")
@patch("asteroid_classifier.data.ingestion.get_config")
def test_ingestion_403_forbidden_logs_and_raises(mock_get_config, mock_get, mock_sleep, custom_sink):
    mock_cfg = MagicMock()
    mock_cfg.data.nasa_neows_api.base_url = "http://test.com"
    mock_cfg.data.nasa_neows_api.timeout_seconds = 30
    mock_cfg.data.storage.raw_data_dir = "data/raw"
    mock_cfg.data.nasa_neows_api.api_key = "FAKE_KEY"
    mock_cfg.data.nasa_neows_api.get.return_value = 7
    mock_get_config.return_value = mock_cfg

    mock_response = MagicMock()
    mock_response.raise_for_status.side_effect = HTTPError("403 Forbidden")
    mock_get.return_value = mock_response

    with pytest.raises(DataIngestionError) as exc_info:
        ingest_nasa_neo_data(start_date="2026-12-01", end_date="2026-12-03")

    assert "NASA API request failed" in str(exc_info.value)
    assert any("403 Forbidden" in m and "WARNING" in m for m in custom_sink.messages)
