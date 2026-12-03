from pathlib import Path

FRONTEND_ROOT = Path(__file__).parents[1] / "frontend" / "src"


def test_frontend_uses_protected_image_endpoint_without_telegram_file_id() -> None:
    product_types = (FRONTEND_ROOT / "types" / "api.ts").read_text()
    api_client = (FRONTEND_ROOT / "lib" / "api.ts").read_text()
    product_card = (FRONTEND_ROOT / "components" / "ProductCard.tsx").read_text()

    assert "photo_file_id" not in product_types
    assert '`/api/v1/products/${productId}/image${versionQuery}`' in api_client
    assert 'getProductImage(product.id, product.image_url, controller.signal)' in product_card
    assert "URL.createObjectURL(image)" in product_card
    assert "src={imageUrl ?? fallbackPhoto}" in product_card
