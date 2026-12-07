[![Discord](https://badgen.net/discord/online-members/zGVYf58)](https://discord.gg/zGVYf58)
![GitHub Release](https://img.shields.io/github/v/release/jackjpowell/uc-intg-lutron)
![GitHub Downloads (all assets, all releases)](https://img.shields.io/github/downloads/jackjpowell/uc-intg-lutron/total)
![Maintenance](https://img.shields.io/maintenance/yes/2026.svg)
[![Buy Me A Coffee](https://img.shields.io/badge/Buy_Me_A_Coffee☕-FFDD00?logo=buy-me-a-coffee&logoColor=white&labelColor=grey)](https://buymeacoffee.com/jackpowell)

# Lutron Caseta Integration for Unfolded Circle Remotes

Easily control your Lutron Caseta lights and scenes directly from your Unfolded Circle Remote. Powered by [uc-integration-api](https://github.com/aitatoi/integration-python-library).

---

## Table of Contents

- [Features](#features)
- [Installation](#installation)
  - [Unfolded Circle Remote](#unfolded-circle-remote)
  - [Docker](#docker)
  - [Docker Compose](#docker-compose)
- [Setup & Configuration](#setup--configuration)
- [Troubleshooting](#troubleshooting)
- [Contributing](#contributing)
- [License](#license)
- [Support](#support)

---

## Features

- **Lights:**  
  - Toggle on/off  
  - Adjust brightness  
  - View state  

- **Scenes:**  
  - Trigger Lutron scenes from your remote

- **Future Plans:**  
  - Support for Cover entities

---

## Installation

### Unfolded Circle Remote

1. **Download** the latest `.tar.gz` release from the [Releases](https://github.com/JackJPowell/uc-intg-lutron/releases) page.
2. **Upload** the file via the Integrations tab in your remote’s web configurator (requires firmware >= 2.0.0).

### Docker

```sh
docker run -d \
  --name=uc-intg-lutron \
  --network host \
  -v $(pwd)/<local_directory>:/config \
  --restart unless-stopped \
  ghcr.io/jackjpowell/uc-intg-lutron:latest
```

Existing deployments with a saved custom command should remove it or set it to
`/opt/venv/bin/python -u intg-lutron/driver.py` when upgrading. Recreate the container
while preserving the `/config` volume. The image installs dependencies at build time.

### Docker Compose

```yaml
services:
  uc-intg-lutron:
    image: ghcr.io/jackjpowell/uc-intg-lutron:latest
    container_name: uc-intg-lutron
    network_mode: host
    volumes:
      - ./<local_directory>:/config
    environment:
      - UC_INTEGRATION_HTTP_PORT=9090   # Optional: set custom HTTP port
    restart: unless-stopped
```

---

## Setup & Configuration

After installation, open the integration in your remote’s web interface:

1. **Scan for Hubs:** The integration will automatically search for Lutron Caseta Smart Hubs on your network.
2. **Manual Entry:** Optionally, you can enter your hub’s IP address manually.
3. **Pairing:** Press the small black button on the back of your hub to complete pairing when prompted.

---

## Troubleshooting

- **Hub not detected?**  
  Ensure your hub and remote are on the same network / vlan. Try manual IP entry.

- **Pairing fails?**  
  The setup process has a short timeout so make sure you are ready to press the button after pressing next. 

- **Need more help?**  
  Reach out on [Discord](https://discord.gg/zGVYf58) or open a [GitHub Issue](https://github.com/JackJPowell/uc-intg-lutron/issues).

---

## Contributing

Contributions are welcome! Please open an issue or pull request.  
See [code and setup guidelines](docs/code_guidelines.md).

```sh
uv sync
uv run python intg-lutron/driver.py
```

### Releases

The build follows [uc-intg-demo](https://github.com/JackJPowell/uc-intg-demo/blob/main/.github/workflows/build.yml)
and calls `JackJPowell/uc-intg-build/.github/workflows/build.yml@v1`.
Keep `driver.json` and `pyproject.toml` versions equal, then push a matching `v` tag.
For a manual release, select the same commit as an existing tag and enter its
version without the `v` prefix. The shared workflow validates versions, generates checksums, and publishes the release
using the matching changelog section for release notes. Manual runs do not create tags.

Archives are named `uc-intg-lutron-<version>-aarch64.tar.gz` and extract directly
to `driver.json` and `bin/driver` with its runtime libraries. The default SHA-256 checksum is published as `lutron_driver.hash`. Docker images remain
`ghcr.io/jackjpowell/uc-intg-lutron`, supporting amd64 and arm64.

The shared workflow currently uses `ubuntu-24.04-arm`, enforces a GLIBC symbol
ceiling of 2.38, pins its own uv tooling, and builds Docker after packaging. These
are upstream differences from the migration specification’s older runner, automatic
lock updates, and parallel builds. Local and Docker commands reconcile the lockfile
automatically. Keep it current before release; the upstream locked install may reject
stale metadata. Native ARM64 CI and validation on a device with glibc 2.38 are still
required; local x86_64 checks cannot establish device compatibility.

When changing Python, update `.python-version` and the existing Docker base image
together. No additional development image is required.

---

## License

Distributed under the MIT License. See [LICENSE](LICENSE) for details.

---

## Support

- **Discord:** [Join the community](https://discord.gg/zGVYf58)
- **Buy Me a Coffee:** [Support the project](https://buymeacoffee.com/jackpowell)
- **GitHub Issues:** [Report bugs or request features](https://github.com/JackJPowell/uc-intg-lutron/issues)

---
