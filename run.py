#!/usr/bin/env python3
import uvicorn

from app.config import get_settings

if __name__ == "__main__":
    settings = get_settings()
    print(settings.port)
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, reload=True)
