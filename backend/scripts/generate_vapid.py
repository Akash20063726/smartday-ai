"""Utility script to generate VAPID public and private keys for Web Push notifications."""
from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid
from py_vapid.utils import b64urlencode


def generate_vapid_keypair() -> tuple[str, str]:
    """Generates a fresh ECDSA P-256 VAPID keypair encoded as base64url strings."""
    vapid = Vapid()
    vapid.generate_keys()
    private_bytes = vapid.private_key.private_numbers().private_value.to_bytes(32, "big")
    public_bytes = vapid.public_key.public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    return b64urlencode(public_bytes), b64urlencode(private_bytes)


if __name__ == "__main__":
    public_key, private_key = generate_vapid_keypair()
    print("# Add these to your local .env and Render Environment Variables (never commit private key!):")
    print(f"VAPID_PUBLIC_KEY={public_key}")
    print(f"VAPID_PRIVATE_KEY={private_key}")
    print("VAPID_CLAIMS_EMAIL=mailto:your-email@example.com")
