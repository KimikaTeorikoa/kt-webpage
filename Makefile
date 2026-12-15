# Makefile for local dev, production build and deploy
# Usage examples:
#  make serve
#  make build                        # uses PROD_BASEURL from .env
#  make build PROD_BASEURL=<url>     # override the local setting
#  make deploy                       # incremental deploy (only changed files)
#  make deploy-full                  # full deploy (overwrite everything)
#
# Load local build and deploy settings when present; never commit .env.
-include .env

.PHONY: serve build validate-data validate check-public-links deploy deploy-full deploy-seminars clean

serve:
	hugo server -D -F --bind 127.0.0.1 --port 1313 --baseURL http://127.0.0.1:1313/

build:
	@test -n "$(PROD_BASEURL)" || (echo "Set PROD_BASEURL in .env or on the make command line" >&2 && exit 1)
	echo "Building with baseURL: $(PROD_BASEURL)"
	hugo -D --minify --cleanDestinationDir --baseURL "$(PROD_BASEURL)"

validate-data:
	python scripts/validate_site_data.py

validate: validate-data build check-public-links

check-public-links:
	@test -d public || (echo "Run 'make build' before deploying" >&2 && exit 1)
	@if find public -type f -name '*.html' -exec grep -nHE 'https?://(localhost|127\.0\.0\.1)(:[0-9]+)?([/\"?#]|$$)' {} +; then \
		echo "Refusing to deploy: generated HTML contains localhost links. Run 'make build' first." >&2; \
		exit 1; \
	fi

deploy-seminars:
	@test -n "$(SFTP_USER)" || (echo "Set SFTP_USER" >&2 && exit 1)
	@test -n "$(SFTP_HOST)" || (echo "Set SFTP_HOST" >&2 && exit 1)
	@test -n "$(REMOTE_PATH)" || (echo "Set REMOTE_PATH" >&2 && exit 1)
	$(MAKE) validate
	scp public/index.html "$(SFTP_USER)@$(SFTP_HOST):$(REMOTE_PATH)/index.html"
	scp public/kt-seminars/index.html "$(SFTP_USER)@$(SFTP_HOST):$(REMOTE_PATH)/kt-seminars/index.html"

# Incremental deploy using lftp mirror --only-newer.
# Only uploads files that are newer than the remote copy.
# Requires a working SSH key for $(SFTP_USER)@$(SFTP_HOST).
deploy: check-public-links
	@test -n "$(SFTP_USER)" || (echo "Set SFTP_USER" && exit 1)
	@test -n "$(SFTP_HOST)" || (echo "Set SFTP_HOST" && exit 1)
	@test -n "$(REMOTE_PATH)" || (echo "Set REMOTE_PATH" && exit 1)
	@echo "Incremental deploy to $(SFTP_USER)@$(SFTP_HOST):$(REMOTE_PATH) ..."
	chmod -R u+rwX,go+rX public
	lftp sftp://$(SFTP_USER)@$(SFTP_HOST) \
		-e "set sftp:auto-confirm yes; set net:max-retries 2; mirror -R --only-newer --verbose public/ $(REMOTE_PATH); bye"

# Full deploy using lftp mirror.
# Overwrites the remote directory completely (use for first deploy or full reset).
deploy-full: check-public-links
	@test -n "$(SFTP_USER)" || (echo "Set SFTP_USER" && exit 1)
	@test -n "$(SFTP_HOST)" || (echo "Set SFTP_HOST" && exit 1)
	@test -n "$(REMOTE_PATH)" || (echo "Set REMOTE_PATH" && exit 1)
	@echo "Full deploy to $(SFTP_USER)@$(SFTP_HOST):$(REMOTE_PATH) ..."
	chmod -R u+rwX,go+rX public
	lftp sftp://$(SFTP_USER)@$(SFTP_HOST) \
		-e "set sftp:auto-confirm yes; set net:max-retries 2; mirror -R --delete --verbose public/ $(REMOTE_PATH); bye"

clean:
	rm -rf public/
