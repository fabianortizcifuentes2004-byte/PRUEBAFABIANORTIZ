# Arquitectura — Clinical Docs (FastAPI)

Documento complementario al README con detalles de las decisiones de diseño.

## Capas y responsabilidades

### Endpoint (HTTP Layer)

**Responsabilidad única**: traducir HTTP ↔ casos de uso. Un endpoint no
contiene lógica de negocio; solo:

- Decodifica la request (schemas Pydantic + `ValidationPipe` equivalente
  automático de FastAPI).
- Extrae contexto (`CurrentPatient`, cliente IP, user-agent).
- Llama al service.
- Devuelve el schema de respuesta.

Si un endpoint crece más de ~30 líneas o tiene condicionales anidadas,
esa lógica probablemente está en el lugar equivocado.

### Service (Application Layer)

Orquesta los casos de uso. Consume repositorios e infraestructura a
través de inyección de dependencias (`Depends`) y nunca importa SQLAlchemy
ni aiosmtplib directamente — esa decisión mantiene la capa testeable
con mocks y le permite sobrevivir a un cambio de infra sin modificarse.

### Domain Entity

Aquí viven las reglas. Un ejemplo deliberado:

```python
class Patient:
    def register_failed_attempt(self, max_attempts: int, lockout_minutes: int) -> None:
        self.failed_login_attempts += 1
        if self.failed_login_attempts >= max_attempts:
            self.locked_until = datetime.now(UTC) + timedelta(minutes=lockout_minutes)
```

El `AuthService` podría tener este `if` embebido, pero entonces la regla
"N intentos fallidos = bloqueo" se dispersaría. Al vivir en la entidad:

- Es testeable sin levantar FastAPI (ver `tests/unit/test_patient_entity.py`).
- Está donde cualquiera la busca primero.
- No puede olvidarse: el llamador no necesita saber de los campos.

### Repository (Infrastructure Layer)

Capa delgada sobre `AsyncSession` de SQLAlchemy. Aporta tres cosas:

1. **Nombres intencionales**: `find_active_for_patient` comunica intención,
   `select(TP).where(TP.used_at.is_(None), ...)` no.
2. **Punto de extensión** para caché, logging, batching sin tocar callers.
3. **Frontera de testabilidad**: los services se mockean contra fakes
   de repositorio, no contra SQLAlchemy.

## Flujo de autenticación

```
┌─────────┐                                              ┌─────────┐
│ Cliente │                                              │   DB    │
└────┬────┘                                              └────┬────┘
     │                                                        │
     │  POST /auth/request-password { cedula }                │
     ├───────────────────────────────────────────────────────►│
     │                                                        │
     │                 ┌────────────────────┐                 │
     │                 │ slowapi (5/min)    │                 │
     │                 ├────────────────────┤                 │
     │                 │ Pydantic validates │                 │
     │                 ├────────────────────┤                 │
     │                 │ AuthService:       │                 │
     │                 │  find_by_cedula    │◄────────────────┤
     │                 │  invalidate prev.  │────────────────►│
     │                 │  generate + bcrypt │                 │
     │                 │  save              │────────────────►│
     │                 │  send mail ─────────┐                │
     │                 └────────────────────┘│                │
     │                                       ▼                │
     │                                  ┌─────────┐           │
     │                                  │  SMTP   │           │
     │                                  └─────────┘           │
     │  200 OK  (neutral response)                            │
     │◄───────────────────────────────────────────────────────┤
     │                                                        │
     │  POST /auth/login { cedula, temporary_password }       │
     ├───────────────────────────────────────────────────────►│
     │                 ┌────────────────────┐                 │
     │                 │ find_active_otp    │◄────────────────┤
     │                 │ bcrypt verify      │                 │
     │                 │ mark_used / lockout│────────────────►│
     │                 │ jwt encode         │                 │
     │                 └────────────────────┘                 │
     │  200 OK { access_token, patient }                      │
     │◄───────────────────────────────────────────────────────┤
     │                                                        │
     │  GET /documents                                        │
     │  Authorization: Bearer <jwt>                           │
     ├───────────────────────────────────────────────────────►│
     │                 ┌────────────────────┐                 │
     │                 │ get_current_patient│                 │
     │                 │  → decode JWT      │                 │
     │                 │  → re-fetch patient│◄────────────────┤
     │                 └────────────────────┘                 │
     │                 ┌────────────────────┐                 │
     │                 │ DocumentsService   │                 │
     │                 │  find_for_patient  │◄────────────────┤
     │                 │  audit log         │────────────────►│
     │                 └────────────────────┘                 │
     │  200 OK { items, total, page }                         │
     │◄───────────────────────────────────────────────────────┤
```

## Flujo de descarga

La descarga es un proceso de dos pasos para que la URL que viaja al
navegador no tenga que llevar el JWT:

```
  ┌─ Step 1: ask for a signed URL ──────────────────────────────┐
  │                                                              │
  │  GET /documents/{id}/download   (Authorization: Bearer X)    │
  │       │                                                      │
  │       ▼                                                      │
  │  DocumentsService.build_download_url(id, ctx)                │
  │       │                                                      │
  │       ├─ _require_owned(id, patient_id)        ← 403/404    │
  │       ├─ document.is_accessible()              ← 404         │
  │       ├─ strategy.build_filename(doc.id)                     │
  │       ├─ storage.build_signed_url(file_key, { exp: 5min })   │
  │       │    └─ HMAC-SHA256 over { key, exp, nonce, filename } │
  │       └─ audit log (success)                                 │
  │                                                              │
  │  → { url: "/api/v1/documents/download/<token>", expires_at } │
  └──────────────────────────────────────────────────────────────┘

  ┌─ Step 2: browser follows the URL ───────────────────────────┐
  │                                                              │
  │  GET /api/v1/documents/download/<token>                      │
  │       │                                                      │
  │       ▼                                                      │
  │  DocumentsController.stream_by_token(token)                  │
  │       ├─ LocalStorage.resolve_signed_token(token)            │
  │       │    ├─ verify HMAC (constant-time compare)            │
  │       │    ├─ verify exp > now                               │
  │       │    └─ return { key, filename }                       │
  │       ├─ LocalStorage.get(key)                               │
  │       └─ Response(buffer, media_type, headers)               │
  │                                                              │
  │  → Content-Disposition: attachment; filename="concepto-..."  │
  │  → Cache-Control: private, no-store                          │
  └──────────────────────────────────────────────────────────────┘
```

Ventajas:

1. El JWT nunca sale del cliente JS — no puede filtrarse por pegar la URL
   en un chat o log de servidor.
2. El token firmado es válido solo para *un* recurso durante *un* intervalo.
3. Para migrar a S3, el paso 1 devuelve una URL pre-firmada de S3; el
   paso 2 desaparece. El cliente no se entera.

## Decisiones técnicas específicas de Python/FastAPI

### SQLAlchemy async (2.0 style)

SQLAlchemy 2.x con `AsyncSession` permite que los endpoints sean
verdaderamente no-bloqueantes. `asyncpg` como driver es significativamente
más rápido que `psycopg2` cuando el servidor está bajo carga moderada.

### pydantic-settings para validación de env

Las variables de entorno se validan al arranque con tipos fuertes y
reglas (e.g. `JWT_SECRET` debe tener al menos 32 caracteres). Errores
de configuración se detectan antes de que la app escuche requests.

### `@lru_cache(maxsize=1)` en `get_settings()` y `get_engine()`

Son singletons efectivos, inicializados perezosamente. FastAPI inyecta
la misma instancia en todo el grafo de dependencias.

### Tipos portables `UUIDType` y `JSONType`

El módulo `app/db/types.py` expone tipos que resuelven a JSONB/UUID
nativos en Postgres pero caen a CHAR(36)/JSON genérico en SQLite.
Eso permite correr la suite de tests en SQLite en memoria sin perder
las ventajas de los tipos nativos de Postgres en producción.

### `with_variant(..., "sqlite")` para enum

Los enums nativos de Postgres se usan por defecto (enforcement a nivel
DB), pero en SQLite se emula con CHECK constraints para que los tests
no se compliquen.

## Decisiones rechazadas (y por qué)

### Una columna `type ENUM` en lugar de `varchar`
Agregar un tipo obligaría a migrar la BD — exactamente lo contrario al
requisito "permitir agregar nuevos tipos de documentos sin cambios
estructurales".

### Guardar el texto plano del OTP "temporalmente en memoria"
Memoria compartida entre réplicas = Redis; Redis = una dependencia más.
Con bcrypt no necesitamos recuperar el texto plano nunca — solo comparar.

### Django REST Framework en lugar de FastAPI
Django es excelente para CRUD con admin; para un módulo centrado en
flujos de negocio con OpenAPI automática, documentos firmados y
validación estricta, FastAPI + Pydantic v2 ofrece mejor alineación.

### Rediseñar los PDFs con reportlab/weasyprint
Fuera del scope. Los PDFs del seed son proof-of-concept del pipeline de
descarga, no de la generación documental — que de todas formas se
delegaría a un motor especializado.
