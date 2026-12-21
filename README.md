# NCP CMP

NAVER Cloud Platform(NCP) 서버 인스턴스를 조회하는 웹 기반 클라우드 관리 포털입니다. 한국어 대시보드에서 계정으로 로그인해 서버 현황과 인스턴스 목록을 확인할 수 있습니다.

## 주요 기능

- NCP 서버 현황 대시보드: 전체·운영 중·정지 서버 수와 최근 인스턴스 표시
- 서버 목록 조회, 페이지 이동, 이름·인스턴스 번호·IP 검색 및 상태 필터
- 관리자, 운영자, 조회자 역할을 사용하는 계정 인증
- 관리자 전용 감사 기록 API (`/api/audit`)
- 인증된 Prometheus 지표, 상태 확인 및 준비 상태 엔드포인트
- Docker 이미지 빌드와 Kubernetes(Kustomize), Argo CD, Jenkins 배포 구성

서버 인스턴스 정보는 NCP API에서 읽어옵니다. 현재 UI는 읽기 전용이며 서버 생성·삭제·시작·정지 기능은 제공하지 않습니다.

## 기술 구성

- Python 3.12, FastAPI, Uvicorn
- SQLAlchemy: 개발용 SQLite, 운영용 PostgreSQL
- 정적 HTML, CSS, JavaScript 프런트엔드
- NCP API Gateway 서명 v2 인증

## 로컬 실행

Python 3.12 이상이 필요합니다.

```bash
git clone <저장소 주소>
cd ncp-cmp
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

`.env.example`을 참고해 환경 변수를 설정합니다. 로컬 개발 기본값은 SQLite(`./data/cmp.db`)입니다. 관리자 계정을 자동 생성하려면 사용자 이름과 14자 이상의 고유한 비밀번호를 지정해야 합니다. NCP 서버 조회에는 NCP API 자격 증명이 필요합니다.

```bash
export APP_ENV=development
export APP_SECRET_KEY='로컬에서_사용할_32자_이상의_임의_문자열'
export DATABASE_URL='sqlite:///./data/cmp.db'
export BOOTSTRAP_ADMIN_USERNAME='admin'
export BOOTSTRAP_ADMIN_PASSWORD='14자_이상의_고유한_비밀번호'
export NCP_REGION_CODE='KR'
export NCP_ACCESS_KEY='NCP_ACCESS_KEY'
export NCP_SECRET_KEY='NCP_SECRET_KEY'
uvicorn app.main:app --reload
```

브라우저에서 `http://127.0.0.1:8000`을 엽니다. NCP 키가 설정되지 않으면 앱은 실행되지만 서버 데이터 조회는 사용할 수 없습니다.

## 환경 변수

| 변수 | 설명 |
| --- | --- |
| `APP_ENV` | 실행 환경. 운영에서는 `production`으로 설정합니다. |
| `APP_SECRET_KEY` | 서명된 로그인 세션 키. 운영에서는 32자 이상의 고유한 임의 값이 필요합니다. |
| `DATABASE_URL` | SQLAlchemy 연결 문자열. 기본값은 `sqlite:///./data/cmp.db`입니다. |
| `BOOTSTRAP_ADMIN_USERNAME` | 최초 관리자 계정을 만들 사용자 이름. |
| `BOOTSTRAP_ADMIN_PASSWORD` | 최초 관리자 비밀번호(14자 이상). 두 bootstrap 값은 함께 설정하거나 모두 생략합니다. |
| `NCP_REGION_CODE` | NCP 조회 리전 코드. 기본값은 `KR`입니다. |
| `NCP_ACCESS_KEY` / `NCP_SECRET_KEY` | NCP API 인증 자격 증명. 서버에 설정하며 브라우저에 전달하지 않습니다. |
| `NCP_API_BASE_URL` | NCP API Gateway 기본 주소. 기본값은 `https://ncloud.apigw.ntruss.com`입니다. |
| `PROMETHEUS_BEARER_TOKEN` | `/metrics` 접근 토큰. 값이 없거나 토큰이 다르면 지표 경로는 404를 반환합니다. |

## 사용자 관리

계정은 `app.manage_users` CLI로 관리합니다. 명령은 현재 `DATABASE_URL`이 가리키는 데이터베이스에 적용되며 비밀번호는 대화형으로 입력합니다.

```bash
python -m app.manage_users create operator1 --role operator
python -m app.manage_users set-role operator1 viewer
python -m app.manage_users reset-password operator1
```

역할은 `admin`, `operator`, `viewer`입니다. 현재 서버 조회는 인증된 사용자에게 제공되며 감사 기록 API는 관리자만 접근할 수 있습니다.

## Docker

```bash
docker build -t ncp-cmp:local .
docker run --rm -p 8000:8000 \
  -e APP_ENV=production \
  -e APP_SECRET_KEY="$APP_SECRET_KEY" \
  -e DATABASE_URL="$DATABASE_URL" \
  -e BOOTSTRAP_ADMIN_USERNAME="$BOOTSTRAP_ADMIN_USERNAME" \
  -e BOOTSTRAP_ADMIN_PASSWORD="$BOOTSTRAP_ADMIN_PASSWORD" \
  -e NCP_REGION_CODE=KR \
  -e NCP_ACCESS_KEY="$NCP_ACCESS_KEY" \
  -e NCP_SECRET_KEY="$NCP_SECRET_KEY" \
  ncp-cmp:local
```

컨테이너는 비루트 사용자로 실행되며 포트 `8000`을 사용합니다. 개발 기본 SQLite DB를 컨테이너에서 유지하려면 `/app/data`에 영속 볼륨을 연결하세요. 운영 환경은 PostgreSQL 사용을 권장하며, 비밀 값은 컨테이너 환경 변수나 Secret 관리 기능으로 주입하세요.

## 배포

`deploy/`에는 Kubernetes 기본 리소스와 운영 Kustomize 오버레이, Ingress, Argo CD Application, 선택적 Prometheus ServiceMonitor 구성이 있습니다. 배포 전 다음 샘플 값을 실제 환경에 맞게 바꿉니다.

- `ghcr.io/replace-me/ncp-cmp` 이미지 주소 및 태그
- `cmp.example.com` 도메인과 TLS Secret
- Argo CD Application의 Git 저장소 주소
- `ncp-cmp-secrets` Secret의 키: 앱 서명 키, bootstrap 관리자 계정, 데이터베이스 URL, NCP API 키, Prometheus 토큰

운영 환경에서는 `APP_SECRET_KEY`를 32자 이상의 고유 값으로 설정하고 `DATABASE_URL`에 PostgreSQL 연결 문자열을 사용해야 합니다. Jenkins 파이프라인은 Python 소스 컴파일 확인 후 Docker 이미지를 빌드하고 GHCR에 게시합니다. GHCR 자격 증명 ID는 `ghcr-credentials`입니다.

## 로컬 설치 현황 (2026-12-21)

개발 환경은 WSL Ubuntu와 Docker Desktop Kubernetes를 함께 사용합니다. CMP와 Jenkins는 WSL에서 실행하고, Argo CD와 모니터링 스택은 `docker-desktop` Kubernetes context에서 실행합니다.

| 구성 요소 | 버전 및 위치 | 접속 주소 |
| --- | --- | --- |
| CMP | Python virtualenv, Uvicorn | `http://127.0.0.1:8000/` |
| Jenkins | 2.580.3, systemd, Java 21 | `http://127.0.0.1:8080/` |
| Argo CD | 3.6.7, Kubernetes `argocd` 네임스페이스 | `https://127.0.0.1:8081/` |
| Grafana | 13.4.0, `kube-prometheus-stack` chart 96.9.1 | `http://127.0.0.1:3000/` |
| Prometheus | 3.17.0, `kube-prometheus-stack` chart 96.9.1 | `http://127.0.0.1:9090/` |
| Loki | 3.7.11, chart 22.6.0, 단일 인스턴스 | `http://127.0.0.1:3100/` |
| Alloy | 1.23.0, chart 1.17.0 | Kubernetes 파드 로그를 Loki로 전송 |

Helm 4.3.3을 사용합니다. Grafana, Prometheus, Loki, Alloy는 `monitoring` 네임스페이스에 설치되어 있고 Grafana의 Loki 데이터 소스는 tenant `monitoring`으로 설정되어 있습니다.

### 로컬 앱 시작

```bash
cd /root/ncp-cmp
source .venv/bin/activate
set -a && source .env && set +a
uvicorn app.main:app --reload
```

### Kubernetes 접속

아래 `kubectl port-forward` 명령은 각기 별도 터미널에서 실행하고, 해당 터미널을 열어 둡니다. Jenkins가 8080 포트를 사용하므로 Argo CD는 8081 포트를 사용합니다.

```bash
kubectl port-forward -n argocd svc/argocd-server 8081:443
kubectl port-forward -n monitoring svc/kube-prometheus-stack-grafana 3000:80
kubectl port-forward -n monitoring svc/kube-prometheus-stack-prometheus 9090:9090
kubectl port-forward -n monitoring svc/loki-gateway 3100:80
```

Grafana 로그인 이름은 `admin`입니다. 초기 비밀번호는 다음 명령으로 확인합니다.

```bash
kubectl -n monitoring get secret kube-prometheus-stack-grafana \
  -o jsonpath='{.data.admin-password}' | base64 -d; echo
```

Argo CD의 초기 관리자 비밀번호는 다음 명령으로 확인합니다. Argo CD 주소는 자체 서명 인증서를 사용합니다.

```bash
kubectl -n argocd get secret argocd-initial-admin-secret \
  -o jsonpath='{.data.password}' | base64 -d; echo
```

## HTTP 경로

| 경로 | 설명 |
| --- | --- |
| `POST /api/auth/login` | 로그인 및 세션 쿠키 발급 |
| `POST /api/auth/logout` | 로그아웃 |
| `GET /api/auth/me` | 로그인 사용자 정보 |
| `GET /api/dashboard` | 대시보드용 NCP 서버 현황 |
| `GET /api/resources/servers?page=0&page_size=50` | 서버 목록 조회(페이지 크기 최대 1000) |
| `GET /api/audit` | 관리자용 최근 감사 기록 최대 100건 |
| `GET /api/health` | 인증된 앱 및 NCP 자격 증명 설정 상태 |
| `GET /healthz` | 프로세스 상태 확인 |
| `GET /readyz` | 데이터베이스 준비 상태 확인 |
| `GET /metrics` | Bearer 토큰으로 보호된 Prometheus 지표 |

## 프로젝트 구조

```text
app/
  main.py             FastAPI 앱, 인증, NCP 연동, API
  manage_users.py     사용자 관리 CLI
  static/             웹 UI
deploy/               Kubernetes, Kustomize, Argo CD, 모니터링 설정
scripts/              systemd 설치 스크립트
Dockerfile
Jenkinsfile
```

## Authentik 포털

`authentik/compose.yml`은 이 프로젝트와 별도로 Authentik과 PostgreSQL을 실행합니다. 설치 환경에서는 Docker 소켓을 worker에 연결하지 않습니다. 비밀 값은 `authentik/.env`에 두며 Git에서 제외됩니다.

```bash
docker compose -f authentik/compose.yml up -d
docker compose -f authentik/compose.yml ps
docker compose -f authentik/compose.yml logs -f server worker
```

초기 DB 마이그레이션이 끝나면 `http://<서버 주소>:9000/if/flow/initial-setup/`에서 `akadmin` 관리자 비밀번호를 설정합니다. 페이지를 포털에 모으려면 관리자 화면에서 각 URL을 **Applications → Applications**에 등록하고 사용자 포털에 표시되도록 설정합니다. 이 포털에 URL을 등록하는 작업만으로 대상 페이지의 인증이 통합되지는 않습니다.

Compose는 HTTP `9000`과 HTTPS `9443` 포트를 호스트 전체 인터페이스에 게시합니다. 외부에서 접속하려면 서버 방화벽에서 포트를 허용하거나 리버스 프록시를 구성하세요. 인터넷에 공개할 때는 HTTPS 도메인과 TLS 프록시를 먼저 구성하는 것을 권장합니다.
