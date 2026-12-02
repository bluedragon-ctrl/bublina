"""Start the server, with HTTPS when certificates are present.

    python run.py                # https://0.0.0.0:8443 if certs/ has cert.pem + key.pem,
                                 # otherwise http://127.0.0.1:8000
    python run.py --http         # force plain HTTP on localhost

Browsers only allow the microphone on https:// or on localhost, so use
HTTPS when a tablet or phone on your Wi-Fi opens the page. See README.
"""
import argparse
from pathlib import Path

import uvicorn

CERTS = Path(__file__).resolve().parent / "certs"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--http", action="store_true", help="plain HTTP, even if certificates exist")
    parser.add_argument("--host", help="bind address (default 0.0.0.0 for HTTPS, 127.0.0.1 for HTTP)")
    parser.add_argument("--port", type=int, help="port (default 8443 for HTTPS, 8000 for HTTP)")
    parser.add_argument("--reload", action="store_true", help="restart on code changes")
    args = parser.parse_args()

    cert, key = CERTS / "cert.pem", CERTS / "key.pem"
    use_https = not args.http and cert.exists() and key.exists()
    options = {"reload": args.reload}
    if use_https:
        options.update(ssl_certfile=str(cert), ssl_keyfile=str(key))
        host, port = args.host or "0.0.0.0", args.port or 8443
    else:
        if not args.http:
            print("No certs/cert.pem + certs/key.pem found: starting plain HTTP on localhost.")
        host, port = args.host or "127.0.0.1", args.port or 8000
    print(f"Open {'https' if use_https else 'http'}://{'localhost' if host in ('0.0.0.0', '127.0.0.1') else host}:{port}")
    uvicorn.run("app.server:app", host=host, port=port, **options)


if __name__ == "__main__":
    main()
