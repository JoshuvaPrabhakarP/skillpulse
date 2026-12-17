"""Who is the caller? Behind a load balancer the direct peer is the balancer, so the rate limiter would see one client."""
import os

TRUSTED_HOPS = int(os.getenv("TRUSTED_PROXY_HOPS", "0"))


def client_ip(request, trusted_hops=None):
    """With trusted_hops=0 the direct peer is the client. With N, the N rightmost X-Forwarded-For entries were added by
    infrastructure we control and the client is the first of them; anything further left was supplied by the caller and
    is never trusted (a forged prefix cannot pick the address the limiter sees)."""
    hops = TRUSTED_HOPS if trusted_hops is None else trusted_hops
    peer = request.client.host if request.client else "unknown"
    if hops <= 0:
        return peer
    parts = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    return parts[-hops] if len(parts) >= hops else peer
