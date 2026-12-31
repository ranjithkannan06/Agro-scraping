> Historical design proposal. For the implemented MongoDB, JWT and HTTP price bridge, see [the current guide](../README.md).

# HarvestHub New Dashboard — Architecture & Security Boundaries

## 1. Architectural Principles
1. **Separation of Concerns**: UI rendering is decoupled from business logic and persistence.
2. **Dual-Portal Segmentation**:
   - `frontend/src/customer/` contains user-facing discovery, pricing trends, and farmer interactions.
   - `frontend/src/developer/` contains administrative tools, system metrics, commission tracking, and rate verification.
3. **Defense in Depth**:
   - Zero credentials in client bundles.
   - CORS strictly allows loopback origins (`localhost:5173`).
   - Rate-limiting and validation on all inbound endpoints.

## 2. Port Allocation Table
| Service | Environment | Port | Protocol | Usage |
|---|---|---|---|---|
| Existing Legacy Backend | WSL2 / Local | 8000 | HTTP/WS | Serving legacy dashboard & APIs |
| Existing MongoDB | WSL2 / Local | 27017 | TCP | Production `harvesthub` data |
| **New Dashboard Backend** | **Local / Host** | **8001** | **HTTP** | **New FastAPI API (`/health`, etc.)** |
| **New Dashboard Frontend**| **Local / Host** | **5173** | **HTTP** | **Vite Dev Server** |

## 3. Session & Security Flow (Future Target)
```
[Client] 
   │ 1. Submits Firebase ID Token
   ▼
[FastAPI Backend (/auth/login)]
   │ 2. Verifies ID Token via Firebase Admin SDK
   ▼
[Redis Session Manager]
   │ 3. Stores user payload in Redis with TTL
   ▼
[Client Response]
   4. Set-Cookie: session_id=... (HttpOnly, Secure, SameSite=Lax)
```
