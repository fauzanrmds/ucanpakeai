"""Exercise both built images on an isolated Docker network; no published ports."""
from pathlib import Path
import secrets
import subprocess
import time
import uuid


def docker(*args, data=None):
    result = subprocess.run(["docker", *args], input=data, capture_output=True)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace"))
    return result.stdout.decode().strip()


def main():
    prefix = "ucan-check-" + uuid.uuid4().hex[:10]
    network, volume, app, edge = [prefix + s for s in ("-net", "-db", "-app", "-edge")]
    cleanup = []
    try:
        docker("network", "create", "--internal", network)
        cleanup.append(["network", "rm", network])
        docker("volume", "create", volume)
        cleanup.append(["volume", "rm", volume])
        password = secrets.token_urlsafe(32)
        docker("run", "--rm", "-i", "--network", network, "-v", volume + ":/data",
               "ucan-app", "init-admin", data=((password+"\n")*2).encode())
        docker("run", "-d", "--name", app, "--network", network, "--network-alias", "app",
               "--read-only", "--tmpfs", "/tmp", "-e", "UCAN_DOMAIN=localhost", "-v", volume+":/data", "ucan-app")
        cleanup.append(["rm", "-fv", app])
        docker("run", "-d", "--name", edge, "--network", network, "-e", "UCAN_DOMAIN=localhost", "ucan-edge")
        cleanup.append(["rm", "-fv", edge])
        for attempt in range(25):
            try:
                ca = docker("exec", edge, "cat", "/data/caddy/pki/authorities/local/root.crt")
                break
            except RuntimeError:
                if attempt == 24:
                    raise
                time.sleep(.4)
        client = Path(__file__).with_name("check_https.py").read_text(encoding="utf-8-sig")
        script = f"ca={ca!r}\npassword={password!r}\n" + client
        print(docker("run","--rm","-i","--network","container:"+edge,"--entrypoint","python","ucan-app","-",data=script.encode()))
    finally:
        for command in reversed(cleanup):
            docker(*command)


if __name__ == "__main__":
    main()
