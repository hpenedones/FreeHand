#!/bin/sh
# Create and trust a self-signed macOS code-signing certificate ("Freehand Local Dev") in the login keychain so local
# `npm run app` builds keep a stable designated requirement and macOS TCC preserves Screen Recording across rebuilds.
set -eu

if [ "$(uname -s)" != "Darwin" ]; then
  echo "setup-dev-cert.sh is only needed on macOS." >&2
  exit 1
fi

NAME="${FREEHAND_DEV_IDENTITY:-Freehand Local Dev}"
KEYCHAIN="$HOME/Library/Keychains/login.keychain-db"

if /usr/bin/security find-identity -v -p codesigning | grep -Fq "\"$NAME\""; then
  echo "Code-signing identity \"$NAME\" is already installed and trusted."
  exit 0
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

cat > "$TMP/cert.conf" <<CERTCONF
[req]
distinguished_name = dn
x509_extensions = codesign
prompt = no

[dn]
CN = $NAME

[codesign]
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature
extendedKeyUsage = critical, codeSigning
CERTCONF

PASS="$(/usr/bin/openssl rand -hex 24)"
/usr/bin/openssl req -x509 -newkey rsa:2048 -nodes -sha256 -days 3650 \
  -keyout "$TMP/key.pem" -out "$TMP/cert.pem" -config "$TMP/cert.conf" 2>/dev/null
/usr/bin/openssl pkcs12 -export -inkey "$TMP/key.pem" -in "$TMP/cert.pem" \
  -out "$TMP/cert.p12" -passout "pass:$PASS"

/usr/bin/security import "$TMP/cert.p12" -k "$KEYCHAIN" -P "$PASS" \
  -T /usr/bin/codesign -T /usr/bin/security >/dev/null
# Trusting a self-signed certificate for code signing prompts once for your macOS password or Touch ID.
/usr/bin/security add-trusted-cert -p codeSign -k "$KEYCHAIN" "$TMP/cert.pem"

if /usr/bin/security find-identity -v -p codesigning | grep -Fq "\"$NAME\""; then
  echo "Installed and trusted code-signing identity \"$NAME\"."
else
  echo "Certificate was imported, but is not listed as a valid code-signing identity." >&2
  exit 1
fi
