"""Check resolved production topology without printing environment values."""

import argparse
import json
import sys


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect-analysis-paused", action="store_true")
    args = parser.parse_args()
    try:
        config = json.load(sys.stdin)
        services = config["services"]
        exposed = {name for name, service in services.items() if service.get("ports")}
        if exposed != {"edge"}:
            raise ValueError("Only the HTTPS proxy may publish host ports")
        for name in ("api", "worker", "dispatcher", "frontend", "postgres", "redis"):
            if not services[name].get("healthcheck"):
                raise ValueError("An application service is missing a health check")
        for name in ("api", "worker", "dispatcher"):
            environment = services[name]["environment"]
            if environment["APP_ENV"] != "production":
                raise ValueError("Backend services must use production settings")
            if not environment["PUBLIC_API_URL"].startswith("https://"):
                raise ValueError("Production API origin must use HTTPS")
            if environment["FRONTEND_URL"] != environment["PUBLIC_API_URL"]:
                raise ValueError("This deployment uses one origin for frontend and API")
            if args.expect_analysis_paused and environment["CLAUDE_API_ENABLED"] != "false":
                raise ValueError("The deployment template must keep paid calls disabled")
            if not any(
                volume.get("target") == "/run/secrets/github-app.pem" and volume.get("read_only")
                for volume in services[name].get("volumes", [])
            ):
                raise ValueError("GitHub private keys must be mounted read-only")
    except (ValueError, KeyError, TypeError) as exc:
        message = str(exc) if type(exc) is ValueError else "Invalid Compose structure"
        parser.exit(1, message + "\n")
    print(
        "Production topology passed: HTTPS edge, private services, health checks and read-only keys"
    )


if __name__ == "__main__":
    main()
