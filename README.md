# Clinical Docs · Módulo de consulta y descarga de documentos clínicos

> Prueba técnica — Desarrollador Backend · Sector salud

API REST para que pacientes se autentiquen con cédula + contraseña temporal
enviada por correo, consulten sus documentos clínicos y los descarguen de
forma segura mediante URLs firmadas.

---

## Índice

1. [Stack y decisiones técnicas](#1-stack-y-decisiones-técnicas)
2. [Arquitectura](#2-arquitectura)
3. [Ejecutar el proyecto](#3-ejecutar-el-proyecto)
4. [Endpoints](#4-endpoints)
5. [Modelo de datos](#5-modelo-de-datos)
6. [Seguridad](#6-seguridad)
7. [Escalabilidad y diseño modular](#7-escalabilidad-y-diseño-modular)
8. [Testing](#8-testing)
9. [Frontend de demostración](#9-frontend-de-demostración)
10. [Estructura de carpetas](#10-estructura-de-carpetas)

---

## 1. Stack y decisiones técnicas

| Capa | Elección | Razón |
|---|---|---|
| Lenguaje | **Python 3.11+** con type hints estrictos | Autocompletado real, menos errores en refactors, `mypy` como red de seguridad. |
| Framework | **FastAPI 0.115** | Async nativo, Pydantic como sistema de tipos compartido entre request/response/domain, OpenAPI autogenerado. |
| ORM | **SQLAlchemy 2.0 async** + **asyncpg** + **PostgreSQL** | Migraciones versionadas (Alembic), tipado fuerte con `Mapped[]`, JSONB para `metadata` dinámico. |
| Auth | **python-jose** + **passlib[bcrypt]** | Estándar de facto. El JWT se verifica contra el patient real en cada request (no solo contra la firma) para poder desactivar cuentas sin listas de revocación. |
| Correo | **aiosmtplib** + **MailHog** en dev | En producción se intercambia por SES/SendGrid modificando solo `infrastructure/mail/mail_service.py`. |
| Almacenamiento | Abstracción `StorageProvider` con driver local por defecto y un *slot* para S3 | Cambiar a S3 es reemplazar una clase, no reescribir la app. |
| Validación | **Pydantic v2** + **pydantic-settings** | Pydantic valida DTOs de request/response; pydantic-settings valida env vars al arranque (fail-fast). |
| Docs | **OpenAPI/Swagger** autogenerado | Disponible en `/api/v1/docs` (Swagger UI) y `/api/v1/redoc`. |
| Observabilidad | `RequestIdMiddleware` + logs estructurados | Cada request tiene un ID que viaja en logs y en errores. |
| Rate limiting | **slowapi** | Protección contra fuerza bruta en los endpoints de auth, con límites más estrictos que el resto de la API. |
| Migraciones | **Alembic** | Migraciones online/offline, autogenerate, uno-a-uno con el schema declarativo. |
| Tests | **pytest** + **pytest-asyncio** + **httpx** | Unit para lógica de dominio/servicios, integration para contratos HTTP. |
| Contenedores | `Dockerfile` multi-stage + `docker-compose` | Reproducibilidad y paridad con producción. |

### ¿Por qué FastAPI y no Django/DRF?

Django REST es espectacular para CRUD clásico con admin. Para un módulo
centrado en flujos de negocio (OTP, URLs firmadas, auditoría), FastAPI
+ Pydantic v2 aporta:

- **Async end-to-end** — desde el request hasta la query SQL.
- **Schemas y validación unificados** — los modelos de Pydantic sirven
  como DTOs, validadores y fuente del OpenAPI. Una sola fuente de verdad.
- **DI nativa** — `Depends()` es más ligero que configurar DRF ViewSets
  + Serializers + Permissions.

### ¿Por qué OTP en lugar de contraseña persistente?

El enunciado lo pide explícitamente, pero además es la elección correcta
para un portal de pacientes: la mayoría accede esporádicamente, no
recuerda contraseñas y tiende a reutilizarlas. El OTP por correo elimina
esa superficie de ataque. Se conserva la columna `password_hash` como
extensión futura para cuentas administrativas u operadores.

---

## 2. Arquitectura

El módulo sigue **arquitectura en capas** (endpoint → service → repository
→ entity), con infraestructura aislada detrás de interfaces:

```
┌──────────────────────────────────────────────────────────────────┐
│                        HTTP Layer                                 │
│   Endpoints · Dependencies · Middleware · Exception handlers      │
└──────────────────────┬───────────────────────────────────────────┘
                       │ Pydantic DTOs (schemas)
┌──────────────────────▼───────────────────────────────────────────┐
│                  Application Layer                                │
│   AuthService · DocumentsService · MailService                    │
│   (casos de uso y orquestación)                                   │
└──────────────────────┬───────────────────────────────────────────┘
                       │ Domain entities
┌──────────────────────▼───────────────────────────────────────────┐
│                    Domain Layer                                   │
│   Patient · Document · TemporaryPassword                          │
│   (reglas: is_locked, is_valid, belongs_to, register_failed_…)    │
└──────────────────────┬───────────────────────────────────────────┘
                       │ Repository interfaces
┌──────────────────────▼───────────────────────────────────────────┐
│                 Infrastructure Layer                              │
│   PatientRepository · DocumentRepository · LocalStorageProvider   │
│   aiosmtplib · SQLAlchemy async / PostgreSQL                      │
└───────────────────────────────────────────────────────────────────┘
```

### Patrones aplicados

- **Repository** para aislar SQLAlchemy de la capa de negocio.
- **Strategy** para tipos de documento: `DocumentTypeRegistry` permite
  registrar nuevos tipos sin tocar la lógica central.
- **Dependency Inversion** para el storage: los casos de uso dependen
  del `StorageProvider` abstracto; el concreto (local/S3) se elige al
  arrancar la aplicación.
- **DTOs** estrictos con Pydantic v2: validación automática de request
  y documentación OpenAPI viven en el mismo schema.

---

## 3. Ejecutar el proyecto

### Requisitos

- Docker + Docker Compose (ruta recomendada), o
- Python 3.11+ y PostgreSQL 14+ locales.

### Opción A — Docker Compose (más rápida)

```bash
# Desde la raíz del repo
docker compose up -d --build

# Esperar a que la API esté saludable
curl http://localhost:8000/api/v1/health

# Ejecutar migraciones y seed dentro del contenedor
docker compose exec api alembic upgrade head
docker compose exec api python -m scripts.seed
```

Esto levanta:

| Servicio | URL | Notas |
|---|---|---|
| API | http://localhost:8000/api/v1 | REST + Swagger |
| Swagger UI | http://localhost:8000/api/v1/docs | "Authorize" → pegar el JWT |
| ReDoc | http://localhost:8000/api/v1/redoc | Alternativa a Swagger UI |
| MailHog | http://localhost:8025 | Bandeja donde aterrizan los OTPs |
| Postgres | localhost:5432 | `postgres/postgres/clinical_docs` |

### Opción B — Local sin Docker

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
# Edita .env con credenciales de Postgres y SMTP
alembic upgrade head
python -m scripts.seed
uvicorn app.main:app --reload
```

### Probar el flujo end-to-end

```bash
# 1) Solicitar OTP
curl -X POST http://localhost:8000/api/v1/auth/request-password \
  -H 'Content-Type: application/json' \
  -d '{"cedula":"1020304050"}'

# 2) Ver el correo en http://localhost:8025 y copiar el código

# 3) Login
curl -X POST http://localhost:8000/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"cedula":"1020304050","temporary_password":"XXXXXXXX"}'

# 4) Listar documentos
curl http://localhost:8000/api/v1/documents \
  -H 'Authorization: Bearer <access_token>'

# 5) Obtener URL firmada
curl http://localhost:8000/api/v1/documents/<id>/download \
  -H 'Authorization: Bearer <access_token>'

# 6) Descargar (la URL firmada no requiere el JWT)
curl -o documento.pdf http://localhost:8000<url-firmada>
```

### Credenciales de demo sembradas

| Cédula | Nombre | Correo |
|---|---|---|
| `1020304050` | María Elena Rodríguez | maria.rodriguez@example.com |
| `1122334455` | Carlos Andrés Martínez | carlos.martinez@example.com |
| `9988776655` | Ana Sofía Hernández | ana.hernandez@example.com |

Cada uno tiene 3 documentos (concepto médico, paraclínicos, examen
complementario) con PDFs reales generados por el seed.

---

## 4. Endpoints

Todas las rutas viven bajo `/api/v1`. Swagger interactivo: `/api/v1/docs`.

### Autenticación

| Método | Ruta | Descripción |
|---|---|---|
| `POST` | `/auth/request-password` | Genera y envía un OTP al correo registrado. **Respuesta neutral** — siempre 200 independientemente de si la cédula existe (anti-enumeración). |
| `POST` | `/auth/login` | Cambia `cedula + temporary_password` por un JWT. |

### Documentos (requieren `Authorization: Bearer <jwt>`)

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/documents?type=&status=&page=&page_size=` | Lista los documentos del paciente autenticado (paginado). |
| `GET` | `/documents/{id}` | Detalle, incluido `metadata`. |
| `GET` | `/documents/{id}/download` | Devuelve una URL firmada con expiración corta. |
| `GET` | `/documents/download/{token}` | *Endpoint interno* al que apunta la URL firmada; streamea el PDF. |

### Operación

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/health` | Liveness. |
| `GET` | `/health/ready` | Readiness — verifica conexión a base de datos. |

### Formato de errores

Todos los errores salen con la misma forma, producida por los handlers
globales:

```json
{
  "status_code": 401,
  "error": "Unauthorized",
  "message": "Invalid credentials",
  "path": "/api/v1/auth/login",
  "timestamp": "2026-04-23T18:30:00.000Z",
  "request_id": "a3f7..."
}
```

### Colección Postman

`docs/postman-collection.json` — importar en Postman/Insomnia.

---

## 5. Modelo de datos

```
patients (1) ────── (N) temporary_passwords
    │
    └─ (1) ────── (N) documents ────── (N) document_access_logs
```

### `patients`
`id` (uuid, PK) · `cedula` (unique) · `full_name` · `email` ·
`password_hash` (nullable, futuro) · `is_active` ·
`failed_login_attempts` · `locked_until` · `created_at` · `updated_at`

### `temporary_passwords`
`id` · `patient_id` (FK) · `code_hash` (bcrypt del OTP) · `expires_at` ·
`used_at` · `invalidated_at` · `request_ip` · `created_at`

Al solicitar un nuevo código, todos los previos se marcan
`invalidated_at` — así solo el último es válido.

### `documents`
`id` · `patient_id` (FK) · `type` (string — no enum) · `title` · `status`
(enum) · `file_key` (opaco; nunca expuesto) · `mime_type` · `file_size` ·
`checksum_sha256` · `metadata` (**jsonb**) · `created_at` · `updated_at`

Decisión clave: `type` como `varchar(64)` en vez de enum SQL. Agregar un
tipo nuevo no requiere migración, solo registrar una nueva
`DocumentTypeStrategy`.

### `document_access_logs`
Append-only: `id` · `document_id` · `patient_id` ·
`action` (`list|view|download`) · `ip_address` · `user_agent` · `success` ·
`denial_reason` · `created_at`.

Exigido de facto por el sector salud: toda consulta o descarga queda
auditada, incluyendo los intentos denegados. En estas trazas se
encuentra la evidencia para responder ante auditorías de Ley 1581/HIPAA.

---

## 6. Seguridad

### Autenticación

- **OTP firmado con bcrypt** (cost 10); el texto plano nunca se persiste.
- **Expiración corta** (configurable; 15 min por defecto).
- **Un solo uso** — `used_at` se marca al autenticar con éxito.
- **Invalidación en cascada** — solicitar un nuevo OTP invalida los previos.
- **Respuesta neutral** en `POST /auth/request-password`: mismo texto,
  mismo status, mismo tiempo de respuesta para cédulas existentes e
  inexistentes (anti user-enumeration).
- **Lockout** tras N intentos fallidos (configurable).
- **Enmascaramiento de correo** en la respuesta de login (`ma****@example.com`).

### Autorización

- JWT firmado con HS256 + `issuer` + `audience`.
- `get_current_patient()` **re-lee el paciente de la base** en cada
  request — permite desactivar cuentas sin mantener una denylist de
  tokens.
- **Defense in depth** en `DocumentsService`: la consulta al repositorio
  ya filtra por `patient_id`, pero además la entidad expone
  `belongs_to()` y el servicio lanza 403 explícito si alguien intenta
  acceder a un documento ajeno. Estos intentos se auditan.

### Descargas

- El cliente nunca recibe el `file_key`; recibe una URL firmada con
  **HMAC-SHA256** y expiración de 5 min por defecto.
- La URL firmada incluye nonce aleatorio, timestamp de expiración y el
  filename final. No requiere JWT para consumirse — el propio token es
  la autorización (y solo esa URL, no otras).
- **Comparación en tiempo constante** (`hmac.compare_digest`) para
  evitar timing side-channels.
- **Path traversal** bloqueado en el driver local: se resuelve la ruta
  absoluta y se verifica que sigue cayendo bajo `base_path`.

### Transport & boundary

- CORS restrictivo configurable por env (`CORS_ORIGINS`).
- Validación automática de request con Pydantic: extras, tipos, rangos.
- `slowapi` con límites específicos más estrictos en los endpoints de
  auth (5 req/min para `request-password`, 10 req/min para `login`).

### Observabilidad

- `X-Request-Id` por request, propagado en logs y en respuestas de error.
- Cada login exitoso, cada fallo, cada descarga (exitosa o denegada)
  queda en `document_access_logs` o en el log estructurado.

### Lo que *no* está aquí, y por qué

- **Refresh tokens**: no los pide el enunciado. Se pueden agregar
  reutilizando `create_access_token` con otra clave secreta.
- **2FA con TOTP**: exageración dado que el propio OTP ya actúa como
  segundo factor por correo.
- **Cifrado at-rest de los PDFs**: responsabilidad del storage backend
  (S3 SSE, disco LUKS, etc.). No tiene sentido duplicarlo en la app.

---

## 7. Escalabilidad y diseño modular

### Nuevos tipos de documento sin tocar el núcleo

El patrón Strategy en `app/document_types/` permite agregar, por
ejemplo, "recetas médicas":

```python
# nuevo-archivo: app/document_types/prescription.py
from app.document_types.registry import DocumentTypeStrategy

class PrescriptionStrategy(DocumentTypeStrategy):
    code = "prescription"
    label = "Fórmula médica"
    def validate_metadata(self, m: dict) -> None: ...
    def build_filename(self, doc_id: str) -> str:
        return f"formula-{doc_id[:8]}.pdf"
```

Y en `app/document_types/builtin.py` → `register_all`:

```python
registry.register(PrescriptionStrategy())
```

Cero migraciones, cero cambios en endpoints, servicios o DTOs.

### Intercambiar el storage

```env
STORAGE_DRIVER=s3
AWS_S3_BUCKET=clinical-docs-prod
```

Implementar `S3StorageProvider(StorageProvider)` (~60 líneas con
`aioboto3`) y agregarlo al factory en
`app/infrastructure/storage/factory.py`. El resto de la app no se entera.

### Hacia microservicios

Cada módulo es autónomo en sus dependencias. Extraer `documents` como
microservicio requeriría:

- exponer la verificación del JWT como librería compartida o como RPC;
- reemplazar el repositorio por un cliente HTTP/gRPC.

Las fronteras ya están en el sitio correcto.

### Puntos preparados para escalar horizontalmente

- **Stateless**: no hay sesión en memoria; cualquier réplica sirve
  cualquier request.
- **Pool de conexiones async** configurado en `DB_POOL_SIZE` y
  `DB_MAX_OVERFLOW`.
- **Pagination** en `/documents` — no hay endpoints que devuelvan listas
  sin tope.
- **Cache-friendly**: los binarios llevan `Cache-Control: private, no-store`
  para evitar que un proxy los comparta entre pacientes.
- **Listo para message queue**: el envío de correos hoy es inline; para
  volumen alto, `MailService._send()` es el único punto que cambiar
  para encolar a Redis/SQS.

---

## 8. Testing

```bash
cd backend
pytest                   # toda la suite
pytest tests/unit        # solo unit tests
pytest --cov=app         # con cobertura
```

### Resultado actual: **47/47 tests pasando**

### Unit (`tests/unit/`)

- `test_auth_service.py` — 11 casos: respuesta neutral para cédula
  desconocida, invalidación de OTPs previos, lockout después de N
  intentos, rechazo de códigos expirados/usados, enmascaramiento de
  correo en la respuesta, etc.
- `test_documents_service.py` — 6 casos: ownership checks, audit de
  accesos denegados, URLs firmadas con filename correcto del strategy.
- `test_patient_entity.py` — 5 casos: reglas de dominio (`is_locked`,
  `register_failed_attempt`, `reset_login_attempts`).
- `test_security.py` — 14 casos: OTP unicidad/alfabeto, bcrypt
  roundtrip, JWT firma/verificación, tokens firmados con HMAC
  (tamper-proof, expiración, constant-time compare), masking de email.
- `test_document_types.py` — 5 casos: registro, conflictos, listado,
  filenames por convención.

### Integración (`tests/integration/`)

- `test_auth_flow.py` — 6 escenarios contra el pipeline HTTP completo
  (incluida la validación Pydantic) contra SQLite en memoria:
  - respuesta neutral para cédulas desconocidas,
  - rechazo de cédulas con formato inválido (400),
  - rechazo de credenciales incorrectas (401),
  - flujo end-to-end (OTP → login → listar → descargar → verificar bytes),
  - intentos de acceso a documentos ajenos devuelven 403.

---

## 9. Frontend de demostración

`frontend/index.html` — un SPA de un solo archivo, sin build step, con
un diseño editorial que ejercita todo el flujo:

1. Formulario de cédula → `POST /auth/request-password`
2. Aviso neutral → el usuario revisa MailHog → copia el OTP
3. Formulario OTP → `POST /auth/login` → token en `localStorage`
4. Dashboard con chips para filtrar por tipo
5. Modal de detalle con los campos de `metadata`
6. Descarga vía URL firmada

Para levantarlo:

```bash
cd frontend
python3 -m http.server 3001
# abrir http://localhost:3001
```

---

## 10. Estructura de carpetas

```
clinical-docs-py/
├── backend/
│   ├── app/
│   │   ├── core/                # config, security, middleware, exception handlers
│   │   ├── db/                  # session, base, tipos portables (UUID/JSON)
│   │   ├── domain/              # entidades SQLAlchemy con reglas
│   │   ├── schemas/             # DTOs Pydantic (auth, documents, errors)
│   │   ├── repositories/        # acceso a datos encapsulado
│   │   ├── services/            # casos de uso (AuthService, DocumentsService)
│   │   ├── infrastructure/
│   │   │   ├── mail/            # aiosmtplib wrapper
│   │   │   └── storage/         # provider abstracto + driver local
│   │   ├── document_types/      # Strategy + registry + built-ins
│   │   ├── api/
│   │   │   ├── deps.py          # dependencias de FastAPI (DI)
│   │   │   └── v1/
│   │   │       ├── endpoints/   # auth, documents, health
│   │   │       └── router.py
│   │   └── main.py              # create_app() con lifespan, middleware, Swagger
│   ├── alembic/
│   │   ├── env.py
│   │   └── versions/            # migración inicial
│   ├── scripts/
│   │   ├── seed.py              # 3 pacientes × 3 documentos + PDFs reales
│   │   └── pdf_writer.py        # generador de PDFs sin deps
│   ├── tests/
│   │   ├── unit/                # 5 archivos, ~41 tests
│   │   └── integration/         # auth flow e2e
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── requirements-dev.txt
│   ├── pyproject.toml           # config de pytest, ruff, mypy
│   ├── alembic.ini
│   └── .env.example
├── frontend/
│   ├── index.html               # SPA monolítica, tema "clinical editorial"
│   └── README.md
├── docs/
│   ├── postman-collection.json
│   └── architecture.md          # Notas extendidas de arquitectura
├── docker-compose.yml           # Postgres + MailHog + API
└── README.md                    # (este archivo)
```

---

## Notas finales

El enunciado enfatiza en su sección 16 que *"el enfoque principal de
esta prueba no es únicamente que el sistema funcione, sino cómo está
construido"*. Las decisiones documentadas arriba — respuestas neutrales
anti-enumeración, re-lectura del paciente en cada JWT, URLs firmadas con
HMAC, Strategy para tipos dinámicos, abstracción del storage, auditoría
obligatoria, validación Pydantic en el arranque, tests de la lógica
security-critical — son precisamente los lugares donde esa diferencia
se materializa.
