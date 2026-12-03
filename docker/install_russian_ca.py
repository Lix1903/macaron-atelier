"""Download T-Bank's documented Russian CA certificates over verified HTTPS."""

from __future__ import annotations

import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request


class HTTPSOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme != "https":
            raise urllib.error.URLError("Refusing non-HTTPS redirect for CA download")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit("usage: install_russian_ca.py ROOT_OUTPUT SUB_OUTPUT")

    files = (
        (
            "https://gu-st.ru/content/Other/doc/russian_trusted_root_ca.cer",
            sys.argv[1],
        ),
        (
            "https://gu-st.ru/content/Other/doc/russian_trusted_sub_ca.cer",
            sys.argv[2],
        ),
    )
    opener = urllib.request.build_opener(
        HTTPSOnlyRedirectHandler(),
        urllib.request.HTTPSHandler(context=ssl.create_default_context()),
    )

    for url, output_path in files:
        with opener.open(url, timeout=45) as response:
            data = response.read(65537)
        if len(data) > 65536:
            raise ValueError(f"CA download from {urllib.parse.urlsplit(url).hostname} exceeds 64 KiB")
        with open(output_path, "wb") as output_file:
            output_file.write(data)


if __name__ == "__main__":
    main()
