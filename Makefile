.DEFAULT_GOAL := all
SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c
.ONESHELL:

CA_DIR := ca
CA_KEY := $(CA_DIR)/private/ca.key
CA_CRT := $(CA_DIR)/certs/ca.crt
CA_CNF := ca.cnf
CA_CRL := $(CA_DIR)/crl/ca.crl.pem

.PHONY: all dirs ca service client revoke fingerprint clean clean-plan

all: dirs ca service client

# Preserve an existing CA database and serial counter; initialize only when absent.
dirs:
	mkdir -p $(CA_DIR)/certs $(CA_DIR)/crl $(CA_DIR)/newcerts $(CA_DIR)/private
	if [ ! -e $(CA_DIR)/index.txt ]; then : > $(CA_DIR)/index.txt; printf '%s\n' 'CA_INDEX=INITIALIZED'; else printf '%s\n' 'CA_INDEX=PRESERVED'; fi
	if [ ! -e $(CA_DIR)/serial ]; then printf '%s\n' '1000' > $(CA_DIR)/serial; printf '%s\n' 'CA_SERIAL=INITIALIZED'; elif [ -s $(CA_DIR)/serial ]; then printf 'CA_SERIAL=PRESERVED value='; cat $(CA_DIR)/serial; else printf '%s\n' 'status=REQUIRE_CONFIRMATION' >&2; printf '%s\n' 'reason=CA serial file exists but is empty; it was not reset.' >&2; printf '%s\n' 'next=Inspect and restore the serial from the preserved CA database backup.' >&2; exit 5; fi

# Root CA: P-384, 10-year validity, SHA-384. Existing key/cert material is never overwritten.
ca: dirs $(CA_KEY)
	if [ ! -s $(CA_KEY) ]; then printf '%s\n' 'status=REQUIRE_CONFIRMATION' >&2; printf '%s\n' 'reason=CA private-key path exists but is empty; it was not overwritten.' >&2; printf '%s\n' 'next=Restore the CA key from its owner-controlled backup or inspect the empty file before generating a new identity.' >&2; exit 5; fi
	if [ -s $(CA_CRT) ]; then
		printf '%s\n' 'CA_CERT=PRESERVED'
		openssl x509 -in $(CA_CRT) -noout -fingerprint -sha384
	elif [ -e $(CA_CRT) ]; then
		printf '%s\n' 'status=REQUIRE_CONFIRMATION' >&2
		printf '%s\n' 'reason=CA certificate path exists but is empty or non-regular; it was not overwritten.' >&2
		printf '%s\n' 'next=Inspect and archive the existing path explicitly before issuing a replacement certificate.' >&2
		exit 5
	else
		openssl req -x509 -new -sha384 -days 3650 -key $(CA_KEY) -out $(CA_CRT) -config $(CA_CNF) -extensions v3_ca
		printf '%s\n' 'CA_CERT=CREATED'
	fi
	if [ -L $(CA_DIR)/cacert.pem ]; then
		if [ "$$(readlink $(CA_DIR)/cacert.pem)" = "ca.crt" ]; then printf '%s\n' 'CA_ALIAS=PRESERVED'; else printf '%s\n' 'status=FAIL_RECOVERABLE' >&2; printf '%s\n' 'reason=Existing CA alias points elsewhere; it was not replaced.' >&2; printf '%s\n' 'next=Inspect ca/cacert.pem and update the alias only after owner review.' >&2; exit 5; fi
	elif [ -e $(CA_DIR)/cacert.pem ]; then
		printf '%s\n' 'status=REQUIRE_CONFIRMATION' >&2
		printf '%s\n' 'reason=ca/cacert.pem exists and is not the expected symlink; it was preserved.' >&2
		printf '%s\n' 'next=Inspect and archive the existing path explicitly before creating the alias.' >&2
		exit 5
	else
		ln -s ca.crt $(CA_DIR)/cacert.pem
		printf '%s\n' 'CA_ALIAS=CREATED'
	fi

$(CA_KEY):
	mkdir -p $(CA_DIR)/private
	openssl ecparam -name secp384r1 -genkey -noout -out $(CA_KEY)
	chmod 600 $(CA_KEY)
	printf '%s\n' 'CA_PRIVATE_KEY=CREATED'

# Existing service identity pairs are preserved. Partial pairs require explicit review.
service: ca
	if [ -s gateone-server.key ] && [ -s gateone-server.crt ]; then
		printf '%s\n' 'SERVICE_IDENTITY=PRESERVED'
		openssl x509 -in gateone-server.crt -noout -fingerprint -sha384
	elif [ -e gateone-server.key ] || [ -e gateone-server.crt ] || [ -e gateone-server.csr ]; then
		printf '%s\n' 'status=REQUIRE_CONFIRMATION' >&2
		printf '%s\n' 'reason=Partial GateOne service certificate material exists; no file was overwritten.' >&2
		printf '%s\n' 'next=Inspect the existing key, certificate, and CSR; archive them before generating a replacement pair.' >&2
		exit 5
	else
		openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -keyout gateone-server.key -out gateone-server.csr -nodes -config $(CA_CNF) -reqexts server_cert
		stamp="$(date -u +%Y%m%dT%H%M%SZ).$$$$"
		cp -p $(CA_DIR)/index.txt "$(CA_DIR)/index.txt.backup.$stamp"
		cp -p $(CA_DIR)/serial "$(CA_DIR)/serial.backup.$stamp"
		printf 'CA_DATABASE_BACKUP=index.txt.backup.%s serial.backup.%s\n' "$stamp" "$stamp"
		openssl ca -batch -config $(CA_CNF) -extensions server_cert -days 90 -in gateone-server.csr -out gateone-server.crt
		printf 'CSR_PRESERVED=%s\n' 'gateone-server.csr'
		openssl x509 -in gateone-server.crt -noout -fingerprint -sha384
	fi

# Existing client identity pairs are preserved. Partial pairs require explicit review.
client: ca
	if [ -s keycloak-client.key ] && [ -s keycloak-client.crt ]; then
		printf '%s\n' 'CLIENT_IDENTITY=PRESERVED'
		openssl x509 -in keycloak-client.crt -noout -fingerprint -sha384
	elif [ -e keycloak-client.key ] || [ -e keycloak-client.crt ] || [ -e keycloak-client.csr ]; then
		printf '%s\n' 'status=REQUIRE_CONFIRMATION' >&2
		printf '%s\n' 'reason=Partial Keycloak client certificate material exists; no file was overwritten.' >&2
		printf '%s\n' 'next=Inspect the existing key, certificate, and CSR; archive them before generating a replacement pair.' >&2
		exit 5
	else
		openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -keyout keycloak-client.key -out keycloak-client.csr -nodes -config $(CA_CNF) -reqexts client_cert
		stamp="$(date -u +%Y%m%dT%H%M%SZ).$$$$"
		cp -p $(CA_DIR)/index.txt "$(CA_DIR)/index.txt.backup.$stamp"
		cp -p $(CA_DIR)/serial "$(CA_DIR)/serial.backup.$stamp"
		printf 'CA_DATABASE_BACKUP=index.txt.backup.%s serial.backup.%s\n' "$stamp" "$stamp"
		openssl ca -batch -config $(CA_CNF) -extensions client_cert -days 90 -in keycloak-client.csr -out keycloak-client.crt
		printf 'CSR_PRESERVED=%s\n' 'keycloak-client.csr'
		openssl x509 -in keycloak-client.crt -noout -fingerprint -sha384
	fi

# Revoke a cert and regenerate the CRL while preserving the previous CRL.
revoke:
	@read -r -p "Enter cert to revoke (e.g. gateone-server.crt): " cert; \
	test -s "$cert"; \
	stamp="$(date -u +%Y%m%dT%H%M%SZ).$$$$"; \
	if [ -e $(CA_DIR)/index.txt ]; then cp -p $(CA_DIR)/index.txt "$(CA_DIR)/index.txt.backup.$stamp"; fi; \
	if [ -s $(CA_CRL) ]; then cp -p $(CA_CRL) "$(CA_CRL).backup.$stamp"; fi; \
	openssl ca -config $(CA_CNF) -revoke "$cert"; \
	tmp_crl="$(CA_CRL).next.$$$$"; \
	openssl ca -config $(CA_CNF) -gencrl -out "$$tmp_crl"; \
	test -s "$$tmp_crl"; \
	mv "$$tmp_crl" $(CA_CRL); \
	printf 'CRL_UPDATED=%s\n' "$(CA_CRL)"

fingerprint: ca
	openssl x509 -in $(CA_CRT) -noout -fingerprint -sha384

clean-plan:
	@printf '%s\n' 'status=PLAN'
	for path in "$(CA_DIR)" gateone-server.* keycloak-client.*; do \
		case "$path" in *.archive.*) continue ;; esac; \
		if [ -e "$path" ] || [ -L "$path" ]; then printf 'ARCHIVE_CANDIDATE=%s\n' "$path"; fi; \
	done
	printf '%s\n' 'next=Review the archive candidates; no files were changed.'

# Reversible archive only. No recursive deletion; explicit owner approval is required.
clean:
	@if [ "$${OWNER_APPROVED_CA_CLEAN:-0}" != "1" ]; then \
		printf '%s\\n' 'status=REQUIRE_CONFIRMATION' >&2; \
		printf '%s\\n' 'reason=This target archives CA private keys, CA database state, certificates, and CSRs.' >&2; \
		printf '%s\\n' 'next=Run make clean-plan, review each candidate, then set OWNER_APPROVED_CA_CLEAN=1 to move them into timestamped archives.' >&2; \
		exit 5; \
	fi
	stamp="$$(date -u +%Y%m%dT%H%M%SZ)"
	paths=()
	archives=()
	for path in "$(CA_DIR)" gateone-server.* keycloak-client.*; do
		case "$$path" in *.archive.*) continue ;; esac
		if [ -e "$$path" ] || [ -L "$$path" ]; then
			archive="$$path.archive.$$stamp"
			if [ -e "$$archive" ] || [ -L "$$archive" ]; then
				printf 'FAIL_RECOVERABLE: archive destination already exists: %s\\n' "$$archive" >&2
				printf '%s\\n' 'next=Choose a new archive timestamp or inspect the existing archive; no paths were moved.' >&2
				exit 6
			fi
			paths+=("$$path")
			archives+=("$$archive")
		fi
	done
	for i in "$${!paths[@]}"; do
		if ! mv -- "$${paths[$$i]}" "$${archives[$$i]}"; then
			printf 'FAIL_RECOVERABLE: could not archive %s to %s\\n' "$${paths[$$i]}" "$${archives[$$i]}" >&2
			printf '%s\\n' 'next=Inspect the visible move error; previously archived paths remain preserved and the remaining paths were not moved.' >&2
			exit 7
		fi
		printf 'ARCHIVED=%s\\n' "$${archives[$$i]}"
	done
