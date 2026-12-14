"""The platform's one FastAPI app: every tool's /api router, plus the built
frontend (a static SPA) when it's there."""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from pfa_tools.core.config import APP_NAME, FRONTEND_BUILD
from pfa_tools.core.i18n import LangMiddleware
from pfa_tools.tools.fulfillment.api import router as fulfillment_router
from pfa_tools.tools.pfacom.api import router as pfacom_router
from pfa_tools.tools.restock.api import router as restock_router
from pfa_tools.tools.temu_management.api import router as temu_router
from pfa_tools.tools.temu_management.shipping.api import router as temu_shipping_router
from pfa_tools.tools.transit.api import router as transit_router


def create_app(frontend: Path = FRONTEND_BUILD) -> FastAPI:
    app = FastAPI(title=APP_NAME)
    app.add_middleware(LangMiddleware)
    app.include_router(fulfillment_router)
    app.include_router(restock_router)
    app.include_router(transit_router)
    app.include_router(pfacom_router)
    app.include_router(temu_router)
    app.include_router(temu_shipping_router)

    @app.get("/api/health")
    def health() -> dict:
        return {"app": APP_NAME}

    if frontend.exists():
        index = frontend / "index.html"
        app.mount("/_app", StaticFiles(directory=frontend / "_app"), name="assets")

        # Any other path is a page of the SPA: serve the file if it exists
        # (favicon etc.), else index.html and let the client router take it.
        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/"):
                raise HTTPException(404)
            target = (frontend / path).resolve()
            if path and target.is_file() and frontend.resolve() in target.parents:
                return FileResponse(target)
            return FileResponse(index)

    return app
