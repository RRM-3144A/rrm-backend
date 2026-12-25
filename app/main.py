from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.rate_limit import RateLimitMiddleware, rate_limiter
from app.routers import (
    approvals,
    auth,
    availability,
    categories,
    health,
    maintenance,
    reservations,
    resources,
    schedule,
    users,
    waitlist,
)

app = FastAPI(title="Research Resource Manager API", version="0.1.0")

# Added before CORSMiddleware so CORS wraps rate limiting (handles OPTIONS and 429 headers).
app.add_middleware(RateLimitMiddleware, limiter=rate_limiter)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Retry-After", "X-RateLimit-Limit", "X-RateLimit-Remaining"],
)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(categories.router)
app.include_router(resources.router)
app.include_router(schedule.router)
app.include_router(availability.router)
app.include_router(maintenance.router)
app.include_router(reservations.router)
app.include_router(approvals.router)
app.include_router(waitlist.router)
