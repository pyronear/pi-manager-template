
.PHONY: require-container help ansible-up ansible-stop ping check-engines \
	init-one-engine deploy-one-engine deploy-one-engine-preprod deploy-all-engines down up \
	install-openvpn install-mediamtx update-mediamtx-conf update-reverse-ssh install-annotation-server \
	install-platform-react-server install-platform-react-preprod-server \
	install-alert-api-server install-alert-api-preprod-server install-temporal-server \
	install-temporal-preprod-server install-crm-server backup-crm-server restore-crm-server \
	install-combined-server init-pi-zero sync-ssh-keys update-os build-push

# The mediamtx config is fully regenerated from groups['engine_servers'], so
# targets that rewrite it must also load the preprod inventory (when the sister
# repo has one); otherwise preprod engines lose their stream path.
PREPROD_INV := $(if $(wildcard inventory/hosts_preprod),-i inventory/hosts_preprod)

# Operational targets must run inside the pyro-ansible container, where the
# sister repo's inventory/host_vars/group_vars are mounted. The Dockerfile sets
# IN_PYRO_ANSIBLE_CONTAINER=1; on the host this guard fails fast instead of
# running ansible against an empty or stale inventory.
require-container:
	@if [ -z "$$IN_PYRO_ANSIBLE_CONTAINER" ]; then \
		echo "This target must run inside the pyro-ansible container."; \
		echo "Run 'make ansible-up' first, then re-run it from the container shell."; \
		exit 1; \
	fi

help:
	@echo "Host targets:"
	@echo "  make ansible-up      build the image and open a shell in the container"
	@echo "  make ansible-stop    stop the container"
	@echo "  make dependencies    install host-side ansible + pre-commit hook"
	@echo "  make build-push COMPONENT=<api|engine|platform> BRANCH=<branch> [PLATFORMS=linux/arm64]"
	@echo "                       build a branch's docker image(s) and push to Docker Hub tagged with the branch name"
	@echo "                       (PLATFORMS overrides the default: amd64+arm64 for engine, amd64 for api/platform)"
	@echo ""
	@echo "Container targets (run after 'make ansible-up'):"
	@echo "  make ping / check-engines / up / down / sync-ssh-keys"
	@echo "  make deploy-all-engines | deploy-one-engine SITE=<host>"
	@echo "  make deploy-one-engine-preprod SITE=<host>  (deploy-engines.yml against inventory/hosts_preprod)"
	@echo "  make init-one-engine SITE=<host> | init-pi-zero SITE=<host>"
	@echo "  make update-os SITE=<host>      (update Pyro OS from the bundle in the sister repo's bundles/)"
	@echo "  make install-openvpn | install-mediamtx | update-mediamtx-conf"
	@echo "  make install-annotation-server | install-platform-react-server"
	@echo "  make install-alert-api-server | install-temporal-server"
	@echo "  make install-platform-react-preprod-server | install-alert-api-preprod-server | install-temporal-preprod-server"
	@echo "                                 (same plays as prod, against inventory/hosts_preprod)"
	@echo "  make install-crm-server | backup-crm-server | restore-crm-server [BACKUP=latest] [FORCE=1]"
	@echo "  make install-combined-server   (traefik + mediamtx + platform + alert API on one VM)"
	@echo "  make update-combined-api | update-combined-platform | update-combined-mediamtx | update-combined-traefik"
	@echo "                                 (redeploy a single service on the combined server)"

ansible-up:
	@if [ -n "$$(git status --porcelain)" ]; then \
		echo "⚠️  Uncommitted changes in this repo will be deployed (playbooks/roles are bind-mounted)."; \
	fi
	@if [ -n "$(REPO_PATH)" ] && [ -n "$$(git -C $(REPO_PATH) status --porcelain 2>/dev/null)" ]; then \
		echo "⚠️  Uncommitted changes in $(REPO_PATH) will be deployed (inventory/host_vars are bind-mounted)."; \
	fi
	@docker compose up -d --build pyro-ansible
	@docker exec -it pyro-ansible sh

ansible-stop:
	@docker compose down pyro-ansible

# Host target: needs the docker daemon and a Docker Hub login with push
# rights on the pyronear organization. COMPONENT/BRANCH/PLATFORMS are passed
# through the environment, not interpolated into the recipe, so branch names
# with shell metacharacters cannot inject commands.
build-push: export BP_COMPONENT = $(COMPONENT)
build-push: export BP_BRANCH = $(BRANCH)
build-push: export PLATFORMS := $(PLATFORMS)
build-push:
	@if [ -z "$$BP_COMPONENT" ] || [ -z "$$BP_BRANCH" ]; then \
		echo "Usage: make build-push COMPONENT=<api|engine|platform> BRANCH=<branch> [PLATFORMS=linux/arm64]"; \
		exit 1; \
	fi
	@bash bin/build-push-images.sh "$$BP_COMPONENT" "$$BP_BRANCH"

ping: require-container
	@ansible all -i inventory/hosts_prod -m ping

check-engines: require-container
	ansible-playbook playbooks/check-engine.yml -i inventory/hosts_prod -l engine_servers

init-one-engine: require-container
	ansible-playbook playbooks/rpi-init.yml -i inventory/hosts_prod $(PREPROD_INV) -l $(SITE),mediamtx_server

deploy-one-engine: require-container
	ansible-playbook playbooks/deploy-engines.yml -i inventory/hosts_prod -l $(SITE)

# Deploy an engine listed in the preprod inventory (e.g. st-peray): same play
# as prod, but api_dns resolves to the preprod alert API via group_vars/envpreprod.
deploy-one-engine-preprod: require-container
	ansible-playbook playbooks/deploy-engines.yml -i inventory/hosts_preprod -l $(SITE)

deploy-all-engines: require-container
	ansible-playbook playbooks/deploy-engines.yml -i inventory/hosts_prod -l engine_servers

down: require-container
	ansible-playbook playbooks/down-engines.yml -i inventory/hosts_prod -l engine_servers

up: require-container
	ansible-playbook playbooks/up-engines.yml -i inventory/hosts_prod -l engine_servers

install-openvpn: require-container
	@bash -c 'set -a; source init_script/.env || exit 1; set +a; ansible-playbook playbooks/deploy-servers.yml -i inventory/hosts_prod -l openvpn'

install-mediamtx: require-container
	ansible-playbook playbooks/deploy-servers.yml -i inventory/hosts_prod -l mediamtx_server

update-mediamtx-conf: require-container
	ansible-playbook playbooks/update-mediamtx.yml -i inventory/hosts_prod $(PREPROD_INV) -l mediamtx_server

update-reverse-ssh: require-container
	ansible-playbook playbooks/update-reverse-ssh.yml -i inventory/hosts_prod -l $(or $(LIMIT_HOSTS),engine_servers)

install-annotation-server: require-container
	ansible-playbook playbooks/deploy-servers.yml -i inventory/hosts_prod -l annotation_server

install-platform-react-server: require-container
	ansible-playbook playbooks/deploy-servers.yml -i inventory/hosts_prod -l platform_react_server

# Preprod targets run the same plays and groups as prod against the preprod
# inventory (inventory/hosts_preprod in the sister repo); preprod-specific
# values are overridden there via group_vars/envpreprod and host_vars.
install-platform-react-preprod-server: require-container
	ansible-playbook playbooks/deploy-servers.yml -i inventory/hosts_preprod -l platform_react_server

install-alert-api-server: require-container
	ansible-playbook playbooks/deploy-servers.yml -i inventory/hosts_prod -l alert_server

install-alert-api-preprod-server: require-container
	ansible-playbook playbooks/deploy-servers.yml -i inventory/hosts_preprod -l alert_server

install-temporal-server: require-container
	ansible-playbook playbooks/deploy-servers.yml -i inventory/hosts_prod -l temporal_server

install-temporal-preprod-server: require-container
	ansible-playbook playbooks/deploy-servers.yml -i inventory/hosts_preprod -l temporal_server

install-crm-server: require-container
	ansible-playbook playbooks/deploy-servers.yml -i inventory/hosts_prod -l crm_server

backup-crm-server: require-container
	ansible crm_server -i inventory/hosts_prod -b -m command -a /usr/local/bin/twenty-backup.sh

# BACKUP=latest or a backup file name; FORCE=1 overwrites an existing workspace
restore-crm-server: require-container
	ansible crm_server -i inventory/hosts_prod -b -m shell \
		-a "FORCE=$(or $(FORCE),0) /usr/local/bin/twenty-restore.sh $(or $(BACKUP),latest)"

install-combined-server: require-container
	ansible-playbook playbooks/deploy-combined.yml -i inventory/hosts_prod -l combined_server

update-combined-api: require-container
	ansible-playbook playbooks/deploy-combined.yml -i inventory/hosts_prod -l combined_server --tags alert_api

update-combined-platform: require-container
	ansible-playbook playbooks/deploy-combined.yml -i inventory/hosts_prod -l combined_server --tags platform

update-combined-mediamtx: require-container
	ansible-playbook playbooks/deploy-combined.yml -i inventory/hosts_prod -l combined_server --tags mediamtx

update-combined-traefik: require-container
	ansible-playbook playbooks/deploy-combined.yml -i inventory/hosts_prod -l combined_server --tags traefik

init-pi-zero: require-container
	ansible-playbook playbooks/rpi-init-pi-zero.yml -i inventory/hosts_prod -l $(SITE)

sync-ssh-keys: require-container
	ansible-playbook playbooks/sync-ssh-keys.yml -i inventory/hosts_prod

# Pyro OS (Yocto) only. SITE is required so that a bad bundle cannot reach the
# whole fleet by accident.
update-os: require-container
	@if [ -z "$(SITE)" ]; then echo "Usage: make update-os SITE=<host>"; exit 1; fi
	ansible-playbook playbooks/update-os.yml -i inventory/hosts_prod $(PREPROD_INV) -l $(SITE)
