import pytest
from unittest.mock import AsyncMock, patch
import httpx
from movie_agent.network.client import check_source_health

@pytest.mark.asyncio
async def test_health_available():
    mock_resp = AsyncMock()
    mock_resp.status_code = 200
    mock_resp.headers = {"content-type":"text/html"}
    mock_resp.text = "<html><title>Test</title>" + "a"*3000
    mock_resp.url = "https://thenkiri.com"
    with patch("movie_agent.network.client.httpx.AsyncClient") as MockClient:
        MockClient.return_value.__aenter__.return_value.get = AsyncMock(return_value=mock_resp)
        h = await check_source_health("https://thenkiri.com")
        assert h.status in ("AVAILABLE","PARTIAL","AVAILABLE_WITH_REDIRECT")

@pytest.mark.asyncio
async def test_health_dns_failure():
    with patch("movie_agent.network.client.httpx.AsyncClient") as MockClient:
        MockClient.return_value.__aenter__.return_value.get = AsyncMock(side_effect=httpx.ConnectError("dns fail"))
        h = await check_source_health("https://nonexistent.invalid")
        assert h.status == "DNS_FAILURE"

@pytest.mark.asyncio
async def test_health_timeout():
    with patch("movie_agent.network.client.httpx.AsyncClient") as MockClient:
        MockClient.return_value.__aenter__.return_value.get = AsyncMock(side_effect=httpx.TimeoutException("timeout"))
        h = await check_source_health("https://thenkiri.com")
        assert h.status == "TIMEOUT"
