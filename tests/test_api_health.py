import httpx

from app.api.main import app


async def test_health_returns_ok() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_health_cors_allows_local_frontend_and_rejects_unknown_origin() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        local_responses = [
            await client.get("/api/v1/health", headers={"Origin": origin})
            for origin in ("http://localhost:5173", "http://127.0.0.1:5173")
        ]
        unknown_response = await client.get(
            "/api/v1/health",
            headers={"Origin": "https://example.com"},
        )

    assert [response.headers["access-control-allow-origin"] for response in local_responses] == [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
    assert all("access-control-allow-credentials" not in response.headers for response in local_responses)
    assert "access-control-allow-origin" not in unknown_response.headers
