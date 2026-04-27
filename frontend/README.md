# Clinical Docs — Frontend

SPA mínima de un solo archivo que consume la API de Clinical Docs (FastAPI).

## Ejecutar

```bash
npx serve . -l 3001
# o
python3 -m http.server 3001
```

Luego abre http://localhost:3001 con la API ya corriendo en `http://localhost:8000`.

## Stack

- HTML + CSS + vanilla JS — sin build step, sin dependencias.
- Fuentes **Fraunces** (serif editorial) e **Inter** (sans) vía Google Fonts.
- Tema "clinical editorial": superficie crema, tinta casi negra y un acento
  granate profundo.

Construido como anexo al módulo backend — el foco de la prueba es la API.
