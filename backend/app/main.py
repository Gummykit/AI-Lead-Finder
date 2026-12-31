from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.routers import auth, crm, leads, missions, outreach, outreach_microsoft, outreach_replies, outreach_sending

app = FastAPI(title="AI Local Opportunity Finder API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=settings.cors_origin_regex,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(missions.router)
app.include_router(leads.router)
app.include_router(crm.router)
app.include_router(outreach.router)
app.include_router(outreach_sending.router)
app.include_router(outreach_replies.router)
app.include_router(outreach_microsoft.router)


@app.get("/health")
async def health():
    return {"status": "ok"}
