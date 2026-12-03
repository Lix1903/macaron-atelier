FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# T-Bank's current API chain uses the Russian Trusted CA. Fetch the CA files
# from the official Gosuslugi source linked by T-Bank, validate the root
# fingerprint and the Sub CA signature, then extend Debian's existing bundle.
COPY docker/install_russian_ca.py /tmp/install_russian_ca.py

RUN set -eu; \
    root_download=/tmp/russian_trusted_root_ca.cer; \
    sub_download=/tmp/russian_trusted_sub_ca.cer; \
    root_ca=/usr/local/share/ca-certificates/russian_trusted_root_ca.crt; \
    sub_ca=/usr/local/share/ca-certificates/russian_trusted_sub_ca.crt; \
    mkdir -p /usr/local/share/ca-certificates; \
    python /tmp/install_russian_ca.py "$root_download" "$sub_download"; \
    if openssl x509 -in "$root_download" -noout >/dev/null 2>&1; then \
        openssl x509 -in "$root_download" -out "$root_ca"; \
    else \
        openssl x509 -inform DER -in "$root_download" -out "$root_ca"; \
    fi; \
    if openssl x509 -in "$sub_download" -noout >/dev/null 2>&1; then \
        openssl x509 -in "$sub_download" -out "$sub_ca"; \
    else \
        openssl x509 -inform DER -in "$sub_download" -out "$sub_ca"; \
    fi; \
    root_fingerprint="$(openssl x509 -in "$root_ca" -noout -fingerprint -sha256 | sed 's/^.*=//')"; \
    test "$root_fingerprint" = 'D2:6D:2D:02:31:B7:C3:9F:92:CC:73:85:12:BA:54:10:35:19:E4:40:5D:68:B5:BD:70:3E:97:88:CA:8E:CF:31'; \
    openssl x509 -in "$sub_ca" -noout -subject -nameopt RFC2253 | grep -F 'CN=Russian Trusted Sub CA' >/dev/null; \
    openssl verify -CAfile "$root_ca" "$sub_ca"; \
    openssl verify -check_ss_sig -CAfile "$root_ca" "$root_ca"; \
    update-ca-certificates; \
    rm -f "$root_download" "$sub_download" /tmp/install_russian_ca.py

# HTTPX defaults to certifi; use the system bundle extended above so existing
# Debian public roots remain trusted alongside the Russian Trusted CA.
ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt

COPY pyproject.toml ./
COPY app ./app
COPY alembic ./alembic
COPY scripts ./scripts
COPY alembic.ini ./

RUN pip install --upgrade pip && pip install .

CMD ["python", "-m", "app.main"]
