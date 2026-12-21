from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Generator
from urllib.parse import urlencode

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, Integer, String, Text, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

BASE_DIR = Path(__file__).resolve().parent
APP_ENV = os.getenv("APP_ENV", "development")
SECRET_KEY = os.getenv("APP_SECRET_KEY", "local-development-key-change-before-deploy")
if APP_ENV == "production" and (len(SECRET_KEY) < 32 or SECRET_KEY == "local-development-key-change-before-deploy"):
    raise RuntimeError("APP_SECRET_KEY must be a unique secret of at least 32 characters in production")

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./data/cmp.db")
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
serializer = URLSafeTimedSerializer(SECRET_KEY, salt="ncp-cmp-session-v1")
class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {"timestamp": datetime.now(timezone.utc).isoformat(), "level": record.levelname,
                 "logger": record.name, "message": record.getMessage()}
        if hasattr(record, "request_method"):
            entry["method"] = record.request_method
            entry["path"] = record.request_path
            entry["status"] = record.request_status
            entry["duration_ms"] = record.request_duration_ms
        return json.dumps(entry, ensure_ascii=False)


_handler = logging.StreamHandler()
_handler.setFormatter(JsonFormatter())
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), handlers=[_handler], force=True)
logger = logging.getLogger("ncp_cmp")

REQUESTS = Counter("cmp_http_requests_total", "HTTP requests", ["method", "path", "status"])
LATENCY = Histogram("cmp_http_request_duration_seconds", "HTTP request duration", ["method", "path"])
NCP_CALLS = Counter("cmp_ncp_api_calls_total", "NCP API calls", ["operation", "status"])


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(256))
    role: Mapped[str] = mapped_column(String(20), default="viewer")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_username: Mapped[str] = mapped_column(String(80), index=True)
    action: Mapped[str] = mapped_column(String(80), index=True)
    resource_type: Mapped[str] = mapped_column(String(80))
    resource_id: Mapped[str] = mapped_column(String(160))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)
    result: Mapped[str] = mapped_column(String(40))
    details: Mapped[str] = mapped_column(Text, default="{}")


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def password_digest(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, digest_hex = stored.split("$", 1)
        actual = password_digest(password, bytes.fromhex(salt_hex)).split("$", 1)[1]
        return hmac.compare_digest(actual, digest_hex)
    except (ValueError, TypeError):
        return False


def bootstrap_admin() -> None:
    username, password = os.getenv("BOOTSTRAP_ADMIN_USERNAME"), os.getenv("BOOTSTRAP_ADMIN_PASSWORD")
    if not username and not password:
        return
    if not username or not password or len(password) < 14:
        raise RuntimeError("Set both BOOTSTRAP_ADMIN_USERNAME and a BOOTSTRAP_ADMIN_PASSWORD with at least 14 characters")
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == username))
        if user is None:
            db.add(User(username=username, password_hash=password_digest(password), role="admin"))
            db.commit()
            logger.info("Bootstrap administrator created")


@asynccontextmanager
async def lifespan(_: FastAPI):
    Path("data").mkdir(exist_ok=True)
    Base.metadata.create_all(engine)
    bootstrap_admin()
    yield


app = FastAPI(title="NCP CMP", version="0.1.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")


@app.middleware("http")
async def observe_requests(request: Request, call_next):
    started = time.perf_counter()
    response = await call_next(request)
    route = request.url.path
    elapsed = time.perf_counter() - started
    if route not in ("/metrics", "/healthz", "/readyz"):
        REQUESTS.labels(request.method, route, str(response.status_code)).inc()
        LATENCY.labels(request.method, route).observe(elapsed)
        logger.info("http_request", extra={"request_method": request.method, "request_path": route,
                                           "request_status": response.status_code,
                                           "request_duration_ms": round(elapsed * 1000, 2)})
    return response


class LoginBody(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


class Principal(BaseModel):
    id: int
    username: str
    role: str


_login_attempts: dict[str, deque[float]] = defaultdict(deque)
_api_attempts: dict[int, deque[float]] = defaultdict(deque)


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get("cmp_session")
    if not token:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")
    try:
        payload = serializer.loads(token, max_age=8 * 60 * 60)
    except (BadSignature, SignatureExpired):
        raise HTTPException(status_code=401, detail="세션이 만료되었습니다. 다시 로그인해 주세요.")
    user = db.get(User, payload.get("uid"))
    if not user:
        raise HTTPException(status_code=401, detail="유효하지 않은 세션입니다.")
    return user


def limit_api_calls(user: User) -> None:
    now = time.monotonic()
    attempts = _api_attempts[user.id]
    while attempts and now - attempts[0] > 60:
        attempts.popleft()
    if len(attempts) >= 60:
        raise HTTPException(status_code=429, detail="API 요청이 많습니다. 잠시 후 다시 시도해 주세요.")
    attempts.append(now)


def require_roles(*roles: str):
    def check(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=403, detail="이 작업을 수행할 권한이 없습니다.")
        return user
    return check


def audit(db: Session, actor: User, action: str, resource_type: str, resource_id: str, result: str, details: dict | None = None) -> None:
    db.add(AuditEvent(actor_username=actor.username, action=action, resource_type=resource_type,
                      resource_id=resource_id, result=result, details=json.dumps(details or {}, ensure_ascii=False)))
    db.commit()


def ncp_signature(method: str, path_and_query: str, timestamp: str, access_key: str, secret_key: str) -> str:
    message = f"{method} {path_and_query}\n{timestamp}\n{access_key}"
    digest = hmac.new(secret_key.encode(), message.encode(), hashlib.sha256).digest()
    import base64
    return base64.b64encode(digest).decode()


def extract_servers(body: dict) -> tuple[list[dict], int]:
    if not isinstance(body, dict):
        raise ValueError("Unexpected NCP server list response")
    result = body
    for key in ("getServerInstanceListResponse", "response"):
        if isinstance(result.get(key), dict):
            result = result[key]
    if not isinstance(result, dict):
        raise ValueError("Unexpected NCP server list response")
    code = str(result.get("returnCode", "0"))
    if code != "0":
        raise ValueError(f"NCP API returned code {code}")
    raw = result.get("serverInstanceList", [])
    if isinstance(raw, dict):
        raw = raw.get("serverInstance", [])
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        raise ValueError("Unexpected NCP server list response")
    total = int(result.get("totalRows", len(raw)))
    return raw, total


async def load_servers(page: int, page_size: int) -> tuple[list[dict], int]:
    access_key = os.getenv("NCP_ACCESS_KEY", "")
    secret_key = os.getenv("NCP_SECRET_KEY", "")
    if not access_key or not secret_key:
        raise HTTPException(status_code=503, detail="NCP API 자격 증명이 설정되지 않았습니다. 운영팀에 문의해 주세요.")
    region = os.getenv("NCP_REGION_CODE", "KR")
    query = urlencode({"regionCode": region, "pageNo": page, "pageSize": page_size, "responseFormatType": "json"})
    path_and_query = f"/vserver/v2/getServerInstanceList?{query}"
    timestamp = str(int(time.time() * 1000))
    base_url = os.getenv("NCP_API_BASE_URL", "https://ncloud.apigw.ntruss.com").rstrip("/")
    headers = {
        "x-ncp-apigw-timestamp": timestamp,
        "x-ncp-iam-access-key": access_key,
        "x-ncp-apigw-signature-v2": ncp_signature("GET", path_and_query, timestamp, access_key, secret_key),
    }
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=5.0)) as client:
            response = await client.get(base_url + path_and_query, headers=headers)
        response.raise_for_status()
        data, total = extract_servers(response.json())
        NCP_CALLS.labels("getServerInstanceList", "success").inc()
        return data, total
    except (httpx.TimeoutException, httpx.RequestError) as exc:
        NCP_CALLS.labels("getServerInstanceList", "network_error").inc()
        logger.warning("NCP request failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="NCP API에 연결할 수 없습니다. 잠시 후 다시 시도해 주세요.")
    except (httpx.HTTPStatusError, ValueError, json.JSONDecodeError) as exc:
        NCP_CALLS.labels("getServerInstanceList", "upstream_error").inc()
        logger.warning("NCP response rejected: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="NCP API 응답을 확인할 수 없습니다. 설정과 권한을 점검해 주세요.")


def normalize_server(row: dict) -> dict:
    status = row.get("serverInstanceStatus", {})
    if not isinstance(status, dict):
        status = {}
    public_ip = row.get("publicIp") or "-"
    private_ip = row.get("privateIp") or "-"
    return {
        "id": str(row.get("serverInstanceNo", "")),
        "name": str(row.get("serverName", "이름 없음")),
        "status": str(status.get("codeName") or status.get("code") or row.get("serverInstanceStatusCode") or "UNKNOWN"),
        "statusCode": str(status.get("code") or row.get("serverInstanceStatusCode") or "UNKNOWN"),
        "publicIp": str(public_ip), "privateIp": str(private_ip),
        "region": str(row.get("region", {}).get("codeName", "KR") if isinstance(row.get("region"), dict) else "KR"),
        "cpu": int(row.get("cpuCount", 0) or 0),
        "memoryBytes": int(row.get("memorySize", 0) or 0),
        "createdAt": str(row.get("createDate", "")),
        "platform": str(row.get("platformType", {}).get("codeName", "-") if isinstance(row.get("platformType"), dict) else "-"),
    }


@app.get("/")
def index():
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/readyz")
def readyz(db: Session = Depends(get_db)):
    try:
        db.execute(select(1))
        return {"status": "ready"}
    except Exception:
        raise HTTPException(status_code=503, detail="database unavailable")


@app.get("/metrics")
def metrics(request: Request):
    token = os.getenv("PROMETHEUS_BEARER_TOKEN", "")
    if not token or not hmac.compare_digest(request.headers.get("authorization", ""), f"Bearer {token}"):
        raise HTTPException(status_code=404, detail="Not found")
    return PlainTextResponse(generate_latest().decode(), media_type=CONTENT_TYPE_LATEST)


@app.post("/api/auth/login")
def login(body: LoginBody, request: Request, response: Response, db: Session = Depends(get_db)):
    now = time.monotonic()
    key = request.client.host if request.client else "unknown"
    attempts = _login_attempts[key]
    while attempts and now - attempts[0] > 60:
        attempts.popleft()
    if len(attempts) >= 10:
        raise HTTPException(status_code=429, detail="로그인 시도가 많습니다. 잠시 후 다시 시도해 주세요.")
    attempts.append(now)
    user = db.scalar(select(User).where(User.username == body.username))
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="아이디 또는 비밀번호를 확인해 주세요.")
    token = serializer.dumps({"uid": user.id})
    response.set_cookie("cmp_session", token, httponly=True, secure=APP_ENV == "production", samesite="strict", max_age=8 * 60 * 60, path="/")
    return {"username": user.username, "role": user.role}


@app.post("/api/auth/logout")
def logout(response: Response):
    response.delete_cookie("cmp_session", path="/")
    return {"ok": True}


@app.get("/api/auth/me")
def me(user: User = Depends(current_user)):
    return {"username": user.username, "role": user.role}


@app.get("/api/dashboard")
async def dashboard(user: User = Depends(current_user)):
    limit_api_calls(user)
    rows, total = await load_servers(0, 1000)
    # Complete dashboard counts over at most 10,000 instances to bound API load.
    for page in range(1, min((total + 999) // 1000, 10)):
        more, _ = await load_servers(page, 1000)
        rows.extend(more)
    servers = [normalize_server(row) for row in rows]
    running = sum(1 for server in servers if server["statusCode"] == "RUN")
    stopped = sum(1 for server in servers if server["statusCode"] == "NSTOP")
    return {"total": total, "running": running, "stopped": stopped, "servers": servers[:6], "region": os.getenv("NCP_REGION_CODE", "KR")}


@app.get("/api/resources/servers")
async def list_servers(page: int = 0, page_size: int = 50, user: User = Depends(current_user)):
    if page < 0 or not 1 <= page_size <= 1000:
        raise HTTPException(status_code=422, detail="페이지 또는 페이지 크기 값이 올바르지 않습니다.")
    limit_api_calls(user)
    rows, total = await load_servers(page, page_size)
    return {"items": [normalize_server(row) for row in rows], "total": total, "page": page, "pageSize": page_size}


@app.get("/api/audit")
def list_audit(user: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    rows = db.scalars(select(AuditEvent).order_by(AuditEvent.occurred_at.desc()).limit(100)).all()
    return [{"actor": row.actor_username, "action": row.action, "resourceType": row.resource_type,
             "resourceId": row.resource_id, "time": row.occurred_at.isoformat(), "result": row.result,
             "details": json.loads(row.details)} for row in rows]


@app.get("/api/health")
def health(user: User = Depends(current_user)):
    return {"ncpConfigured": bool(os.getenv("NCP_ACCESS_KEY") and os.getenv("NCP_SECRET_KEY")), "role": user.role}
