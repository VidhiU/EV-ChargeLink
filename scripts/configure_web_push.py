import argparse
import base64
import os
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit


def generate_private_key() -> str:
    pem = subprocess.check_output(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout"],
                                  stderr=subprocess.DEVNULL)
    der = subprocess.check_output(["openssl", "ec", "-outform", "DER"], input=pem, stderr=subprocess.DEVNULL)
    return base64.urlsafe_b64encode(der).decode().rstrip("=")


def configure(path: Path, subject: str) -> None:
    lines = path.read_text().splitlines() if path.exists() else []
    names = ("CHARGELINK_WEB_PUSH_PRIVATE_KEY", "CHARGELINK_WEB_PUSH_SUBJECT")
    existing = dict(line.split("=", 1) for line in lines if line.startswith(tuple(name + "=" for name in names)))
    private_key = existing.get(names[0], "").strip().strip("\"'") or generate_private_key()
    values = {names[0]: private_key, names[1]: subject}
    lines = [line for line in lines if not line.startswith(tuple(name + "=" for name in names))]
    lines.extend(f"{name}={value}" for name, value in values.items())
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temporary:
        temporary.write("\n".join(lines) + "\n")
        temporary_path = temporary.name
    os.chmod(temporary_path, 0o600)
    os.replace(temporary_path, path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Configure persistent local ChargeLink Web Push credentials.")
    parser.add_argument("--subject", required=True, help="A public contact URI, such as mailto:admin@example.com or an HTTPS contact page.")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    args = parser.parse_args()
    contact = urlsplit(args.subject)
    if any(character.isspace() for character in args.subject) or not (
        (contact.scheme == "mailto" and "@" in contact.path) or (contact.scheme == "https" and contact.hostname)
    ):
        parser.error("Provide a valid mailto or HTTPS contact URI.")
    configure(args.env_file, args.subject)
    print(f"Web Push configured in {args.env_file}. Restart the API and worker to apply it.")
