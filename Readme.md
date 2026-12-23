# Raspberry Pi Ansible Automation

Ansible playbooks and roles to manage the Pyronear Raspberry Pi fleet (wildfire
detection engines) and the backing servers (alert API, platform, mediamtx,
openvpn, annotation, temporal).

This repository is a **template**: it holds the playbooks, roles and tooling but
**no inventory and no secrets**. The inventory, `host_vars/`, `group_vars/` and
the vault password live in a sister repo (`pi-manager-X`), glued in through
`REPO_PATH`. You should not need to modify this repository to onboard a new site
— per-site work happens in the sister repo.

## Pyronear services

The services this repo deploys, and where their code lives:

| Service | What it does | Repo |
|---|---|---|
| **Engine** | Runs on each Raspberry Pi. Analyzes the camera streams, detects smoke and pushes alerts to the alert API. Ships with `pyro-camera-api`, a local API to control the cameras. | [pyro-engine](https://github.com/pyronear/pyro-engine) |
| **Alert API** | Central FastAPI + PostgreSQL service. Stores organizations, cameras, detections and alerts; engines authenticate against it to post detections. | [pyro-api](https://github.com/pyronear/pyro-api) |
| **Platform** | React web app used to monitor and acknowledge alerts (docker image `pyronear/pyro-platform-react`). | [pyro-platform](https://github.com/pyronear/pyro-platform) |
| **MediaMTX** | Media server relaying the live camera streams; each engine registers a stream path so streams are viewable from the platform. | [bluenviron/mediamtx](https://github.com/bluenviron/mediamtx) (config managed here) |
| **OpenVPN** | VPN server; every engine and API server gets a client, so the whole fleet is reachable remotely over the VPN. | [ansible-role-openvpn](https://github.com/pyronear/ansible-role-openvpn) |
| **Traefik** | Reverse proxy and TLS termination in front of the services on the combined server. | role in this repo |
| **Reverse SSH** | Fallback access: each engine keeps an SSH tunnel open to a bastion server, used when the VPN is down. | role in this repo |

### Secondary services

| Service | What it does | Repo |
|---|---|---|
| **Temporal API** | Serves the temporal smoke-detection model (docker image `pyronear/temporal-model-api`), used to confirm detections over time. | [temporal-model](https://github.com/pyronear/temporal-model) |
| **Annotation** | Annotation API + web app to label detection sequences and build training datasets. | [pyro-annotator](https://github.com/pyronear/pyro-annotator) |
| **CRM** | Twenty CRM for partners, deals and grants, with nightly encrypted backups to S3. | [twentyhq/twenty](https://github.com/twentyhq/twenty) |

## How it works

Ansible runs **inside a Docker container** (`pyro-ansible`). The sister repo's
inventory, `host_vars` and `group_vars` are bind-mounted straight into the
container (see `docker-compose.yml`), so there is no copy step to run.

## Setup

1. Clone the sister `pi-manager-X` repo next to this one.
2. Create a `.env` at the repo root from `.env.template` and set `REPO_PATH`,
   `VAULT_PASSWORD_FILE` and `SSH_PRIVATE_KEY_FILE` (see `.env.template`).
3. To seed the API database for a new site, fill `init_script/.env`
   (copy `init_script/.env.ex`).

## Usage

Build the image and drop into a shell inside the container:

```bash
make ansible-up
```

From that shell, run any target below. The operational targets only work inside
the container; running them on the host fails fast with a reminder. When you're
done, exit the shell and stop the container from the host with `make ansible-stop`.

### Fleet / engine targets

```bash
make ping                          # ping all hosts in inventory/hosts_prod
make check-engines                 # verify engine containers are running + healthy
make deploy-all-engines            # deploy-engines.yml on every engine
make deploy-one-engine SITE=<host> # deploy-engines.yml on a single host
make deploy-one-engine-preprod SITE=<host>   # same play, against inventory/hosts_preprod
make init-one-engine  SITE=<host>  # rpi-init.yml on a single host (+ mediamtx)
make init-pi-zero     SITE=<host>  # rpi-init-pi-zero.yml on a single Pi Zero
make up / make down                # start / stop engine docker-compose stacks fleet-wide
make sync-ssh-keys                 # push authorized SSH keys to all hosts
```

What the main targets actually do:

- **`init-one-engine`** — one-time OS setup of a new Pi: hostname, wifi,
  docker, OpenVPN client, reverse SSH tunnel, Grafana Alloy monitoring and
  static IP. Also registers the site's stream path on the mediamtx server.
- **`deploy-one-engine` / `deploy-all-engines`** — (re)deploys the engine
  application: pulls the `pyro-engine` and `pyro-camera-api` images, fetches a
  fresh API token per camera, writes `credentials.json` and `.env`, then
  restarts the docker-compose stack. Also installs the daily-reboot and
  watchdog cron jobs. Run it again to ship an engine update.
  Temporal validation of alerts runs on the device by default (third image
  `pyro-temporal-api`, needs pyro-engine 1.0.24 or later); set
  `temporal_enabled: false` in the sister repo for engines on an older version.
  Set `crop_refine: true` for a station to re-detect small boxes on a native
  crop of the camera frame (needs a pyro-engine version with `CROP_REFINE`).
  Set `native_crops: true` to send a native resolution crop of each box with
  the alerts (needs a pyro-engine version with `NATIVE_CROPS` and pyro-api
  1.0.19 or later).
  Set `temporal_native_frames: true` to score temporal events on the camera
  frame at its native size (needs a pyro-engine version with
  `TEMPORAL_NATIVE_FRAMES`; about 270 MB more RAM in `pyro-temporal-api` with
  4K cameras).
  Set `camera_shift: true` to send how far each pose moved from its reference
  image with the alerts (needs a pyro-engine version with `CAMERA_SHIFT` and
  pyro-api 1.0.20 or later).
- **`check-engines`** — verifies the engine containers are up and healthy on
  every engine; use it after a deploy or when a site looks silent.
- **`init-pi-zero`** — sets up a Pi Zero (wifi, static IP, watchdog scripts).
  Engines and Pi Zeros watchdog each other through power relays — see
  [watchdog-setup](./docs/howto/watchdog-setup.md).

#### Typical workflow for a new Pi

1. Seed the API database from `init_script/` (`create_orga.py`,
   `create_user.py`, `create_cameras.py`) and write the returned IDs into the
   site's `host_vars` in the sister repo (`site_config/app.py` can generate it).
2. `make init-one-engine SITE=<host>` — base system, VPN, static IP.
3. `make deploy-one-engine SITE=<host>` — deploy the detection stack.
4. `make check-engines` — confirm the containers are running and healthy.

The full walkthrough lives in
[How to configure a new raspberry](./docs/howto/how-to-configure-a-new-raspberry.md).

### Fake cameras on a test station

A test station can run fake Reolink cameras, to generate alerts from replayed
smoke frames. Test stations only: `pyro-camera-api` waits for the fake cameras
to be healthy, so a broken one also takes down the real cameras of the site. The fake camera is the `pyronear/fake-camera` image
from [pyro-envdev](https://github.com/pyronear/pyro-envdev)
(`containers/fake_camera`); `pyro-camera-api` and the engine talk to it like to
a real camera. The alerts go to whichever camera the entry names, in any
organization (on preprod: organization `fake-cam`, cameras `fake-cam-01`, id 41,
pose 167, and `fake-cam-02`, id 42, pose 168). In the site's `host_vars`, add the
camera to `config_json`, keyed by `127.0.0.1:<port>`, and list the containers in
`fake_cameras`. The fake cameras use the host network, like the rest of the
engine stack, so each one listens on its `port` on every interface of the Pi:

```yaml
config_json: |
  {
      "127.0.0.1:8443": {
          "name": "fake-cam-01", "adapter": "reolink", "type": "static",
          "id": "41", "pose_ids": [167], "poses": [], "bbox_mask_url": "", "token": ""
      }
  }
fake_cameras:
  - name: fakecam-1
    port: 8443
    camera: croix-augas-01       # whose frames to play: croix-augas-01 or nemours-02
    loop: true                   # replay forever
```

`deploy-one-engine` then writes a `docker-compose.override.yml` next to the
engine compose with one container per entry, playing `smoke-then-clear` (the
scenario embedded in the image). Names and ports must be unique, names must
differ from the engine services (`engine`, `pyro-camera-api`,
`pyro-temporal-api`), and ports 8081 and 8082 are taken by the engine stack. To
drop cameras, remove them from `fake_cameras` and deploy again: the role removes
the fake camera containers that are no longer listed. The role owns
`docker-compose.override.yml`: on a host without `fake_cameras` it deletes the
file, so do not put anything else in it.

### Server targets

```bash
make install-openvpn                 # deploy-servers.yml -l openvpn
make install-mediamtx                # deploy-servers.yml -l mediamtx_server
make update-mediamtx-conf            # refresh mediamtx streams config only
make install-annotation-server
make install-platform-react-server
make install-platform-react-preprod-server   # same plays, against inventory/hosts_preprod
make install-alert-api-server
make install-alert-api-preprod-server        # same plays, against inventory/hosts_preprod
make install-temporal-server
make install-temporal-preprod-server         # same play, against inventory/hosts_preprod
make install-combined-server         # deploy-combined.yml: traefik + mediamtx + platform + alert API on one VM
```

`install-openvpn` sources `init_script/.env` before running.

To redeploy a single service on the combined server (e.g. ship an API update)
without touching the others:

```bash
make update-combined-api             # alert API only
make update-combined-platform        # platform only
make update-combined-mediamtx        # mediamtx only
make update-combined-traefik         # traefik only
```

`install-combined-server` deliberately does **not** install an OpenVPN client
(no reboot on a routine deploy). If the alert API on the combined VM must reach
VPN-only engines, install the client with the opt-in `vpn` tag:

```bash
ansible-playbook playbooks/deploy-combined.yml -i inventory/hosts_prod \
  -l combined_server --tags vpn
```

This installs the client (cert generated on the OpenVPN server), routes the
`192.168.255.0/24` engine subnet over the tunnel, applies the OpenVPN 2.6+ DCO
fix, enables the service on boot, and **reboots** the VM. It requires
`openvpn_client_password` in the combined host's `host_vars` vault (the same
value the engines use).

### CRM (Twenty)

```bash
make install-crm-server                       # traefik + Twenty on the crm_server host
make backup-crm-server                        # run a backup now (also runs nightly via cron)
make restore-crm-server BACKUP=latest         # restore from S3 (or BACKUP=<file name>)
```

The `twenty` role deploys Twenty (server, worker, Postgres, Redis) behind the
shared traefik, writes the secrets from the vault (see
`group_vars/template/crm_server/vars.yml`), installs the last-contact trigger and
schedules `/usr/local/bin/twenty-backup.sh`. Each backup is one gpg-encrypted
archive (database dump + uploaded files) in the S3 bucket; set the retention as
a lifecycle rule on the bucket. The DNS record must be "DNS only" in Cloudflare
(traefik gets its certificate through the TLS challenge).

The restore refuses to overwrite a database that already holds a workspace
unless `FORCE=1`. Restores only work into the Twenty version that made the
backup (`twenty_version`), and `twenty_encryption_key` must be the original one.
To move to a new VM: deploy it with `install-crm-server`, then
`restore-crm-server BACKUP=latest`, then `install-crm-server` again: the
hourly last-contact jobs are only scheduled for workspaces that already exist.

### Deploy and test a branch on preprod

To try a PR branch of a service before it is merged, build its docker image(s)
from that branch and push them to Docker Hub tagged with the branch name, then
point the target host at that tag and redeploy:

```bash
make build-push COMPONENT=api      BRANCH=<branch>   # pyro-api          -> pyronear/alert-api:<tag> (amd64)
make build-push COMPONENT=engine   BRANCH=<branch>   # pyro-engine       -> pyro-engine + pyro-camera-api + pyro-temporal-api :<tag> (amd64+arm64)
make build-push COMPONENT=platform BRANCH=<branch>   # pyro-platform -> pyronear/pyro-platform-react:<tag> (amd64)
```

The engine is built for both Raspberry Pis (arm64) and x86 servers (amd64),
like the pyro-engine CI: one tag holds both images and docker pulls the one
matching the host. Add `PLATFORMS=` to build for other platforms than the
default above, for example arm64 only for a faster build when only Pis need it:

```bash
make build-push COMPONENT=engine BRANCH=<branch> PLATFORMS=linux/arm64
```

The tag is the branch name without its type prefix, sanitized for docker
(`feat/my-fix` -> `my-fix`); the script prints it. Tags that could overwrite
a release (`latest`, `main`, version numbers like `1.0.11`) are refused.
Unlike the deploy targets, this runs **on the host**: it needs the docker
daemon (with buildx) and a Docker Hub login with push rights on the
`pyronear` organization.
Cross-architecture builds need QEMU/binfmt (Docker Desktop ships it; on bare
Linux install `qemu-user-static`).
Building several platforms at once (the engine default) fails with the classic
`docker` builder driver unless the containerd image store is on ("Multi-platform
build is not supported for the docker driver"). Run `docker buildx create --use`
once, or turn on the containerd image store.

To deploy it, set the image tag in the sister repo to the pushed tag:
`platform_react_docker_version` / `alert_api_docker_version` in
`inventory/group_vars/envpreprod/vars.yml`, `pyro_engine_docker_tag` in the
engine's `host_vars` (host-level, `engine_servers` outranks `envpreprod`).

#### Example: deploy the platform branch `feat/my-specific-branch` on preprod

```bash
# 1. On the host: pass the full branch name, as shown on GitHub.
#    Pushes pyronear/pyro-platform-react:my-specific-branch
make build-push COMPONENT=platform BRANCH=feat/my-specific-branch

# 2. In the sister repo, inventory/group_vars/envpreprod/vars.yml:
#      platform_react_docker_version: my-specific-branch

# 3. In the container: redeploy (compose pulls the tag and recreates)
make install-platform-react-preprod-server
```

The API works the same with `COMPONENT=api`, the `alert_server` group and
`make install-alert-api-preprod-server`. For engines, set
`pyro_engine_docker_tag` then `make deploy-one-engine SITE=<host>` — note
this target uses `inventory/hosts_prod`; for a host that only exists in the
preprod inventory, run the playbook directly:
`ansible-playbook playbooks/deploy-engines.yml -i inventory/hosts_preprod -l <host>`.

When you push the **same branch again** after new commits, the tag doesn't
change, so compose keeps the stale local image (it only pulls *missing*
images). Force the pull before redeploying — engines don't need this, the
engine role always force-pulls:

```bash
ansible platform_react_server -i inventory/hosts_preprod -b \
  -m community.docker.docker_image \
  -a "name=pyronear/pyro-platform-react:<tag> source=pull force_source=true"
```

Note for the platform: `/config/app-config.js` served to the browser is
templated by ansible (`roles/platform_react`), not taken from the image — a
branch that adds config keys needs them added to the template too, otherwise
the app falls back to its built-in defaults.

## Adding a new Raspberry Pi

See [How to configure a new raspberry](./docs/howto/how-to-configure-a-new-raspberry.md).

## Directory structure

- **playbooks/** — playbooks per task (engine deploy, server deploy, checks).
- **roles/** — custom and vendored roles.
- **init_script/** — Python helpers to seed the API DB before onboarding a site.
- **docker/** — Dockerfile, entrypoint and container-side `ansible.cfg`/`Makefile`.

Sensitive data is stored vault-encrypted in the sister repo.
