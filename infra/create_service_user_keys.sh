#!/usr/bin/env bash
# =============================================================================
# Generate a key pair for each service user and register the public key in Snowflake.
#
# Private keys stay in ~/.snowflake/keys/ (chmod 600) and are never committed. For CI,
# their contents go into GitHub repository secrets. Public keys are not secret.
#
# Re-running is safe: an existing key file is reused and re-registered. To rotate, delete
# the user's .p8/.pub files, re-run, then update the matching GitHub secret. (The old key
# stops working immediately; Snowflake's RSA_PUBLIC_KEY_2 slot would allow a zero-downtime
# rotation, not needed at this scale.)
#
# Usage:  bash infra/create_service_user_keys.sh LOADER_SVC DBT_SVC
# Needs:  snow CLI default connection with SECURITYADMIN or ACCOUNTADMIN.
# =============================================================================
set -euo pipefail

KEY_DIR="$HOME/.snowflake/keys"
mkdir -p "$KEY_DIR" && chmod 700 "$KEY_DIR"

for USER_NAME in "$@"; do
  name=$(echo "$USER_NAME" | tr '[:upper:]' '[:lower:]')
  private_key="$KEY_DIR/${name}.p8"
  public_key="$KEY_DIR/${name}.pub"

  if [[ -f "$private_key" ]]; then
    echo "$USER_NAME: key already exists at $private_key (delete it to rotate)"
  else
    openssl genrsa 2048 2>/dev/null | openssl pkcs8 -topk8 -inform PEM -nocrypt -out "$private_key"
    openssl rsa -in "$private_key" -pubout -out "$public_key" 2>/dev/null
    chmod 600 "$private_key" "$public_key"
    echo "$USER_NAME: generated new key pair in $KEY_DIR"
  fi

  body=$(grep -v "PUBLIC KEY" "$public_key" | tr -d '\n')
  snow sql -q "USE ROLE SECURITYADMIN; ALTER USER $USER_NAME SET RSA_PUBLIC_KEY = '$body';" >/dev/null

  # Verify the server now has exactly this key
  local_fp="SHA256:$(openssl rsa -pubin -in "$public_key" -outform DER 2>/dev/null | openssl dgst -sha256 -binary | openssl enc -base64)"
  server_fp=$(snow sql -q "USE ROLE SECURITYADMIN; DESC USER $USER_NAME ->> SELECT \"value\" FROM \$1 WHERE \"property\" = 'RSA_PUBLIC_KEY_FP';" --format json \
    | python3 -c "import json,sys; print([r for res in json.load(sys.stdin) if isinstance(res,list) for r in res][-1]['value'])")
  if [[ "$local_fp" == "$server_fp" ]]; then
    echo "$USER_NAME: public key registered (fingerprint matches)"
  else
    echo "$USER_NAME: FINGERPRINT MISMATCH local=$local_fp server=$server_fp" >&2
    exit 1
  fi
done
