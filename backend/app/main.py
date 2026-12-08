# # app/main.py
# from fastapi import FastAPI
# from fastapi.middleware.cors import CORSMiddleware

# from app.api.routes import router

# app = FastAPI(title="VK Veri Toplama ve Görüntüleme Paneli", version="1.0.0")

# app.add_middleware(
#     CORSMiddleware,
#     allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
#     allow_credentials=True,
#     allow_methods=["*"],
#     allow_headers=["*"],
# )

# app.include_router(router)


# @app.get("/health")
# def health():
#     return {"status": "ok"}


from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.services.collector import cleanup_stale_runs


@asynccontextmanager
async def lifespan(app: FastAPI):
    # İstersen açılışta da önceki beklenmedik kapanmalardan kalan kayıtları temizleyebilirsin:
    # cleanup_stale_runs("Önceki oturum beklenmedik şekilde sonlandığı için kayıt kapatıldı.")
    yield
    cleanup_stale_runs("Backend kapatıldığı için yarım kalan çalışma sonlandırıldı.")


app = FastAPI(
    title="VK Veri Toplama ve Görüntüleme Paneli",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)


@app.get("/health")
def health():
    return {"status": "ok"}