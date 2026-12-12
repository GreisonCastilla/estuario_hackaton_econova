# Guía de despliegue

**Backend RDOP en Render · Frontend en Vercel · ESP32 y teléfono en vivo**

Esta guía publica la plataforma completa en internet: el backend (Rust) en **Render**, el frontend (React) en **Vercel**, y la capa en vivo para el teléfono y la ESP32. Está repetida en los dos repositorios:

| Repositorio | Contiene | Archivo |
|---|---|---|
| [`ecopetrol-frontend-estuario`](https://github.com/kaponeminusone/ecopetrol-frontend-estuario) | Interfaz web, mando del teléfono, programa de la ESP32 | `docs/DESPLIEGUE.md` |
| [`estuario_hackaton_econova`](https://github.com/GreisonCastilla/estuario_hackaton_econova) | Pipeline de análisis (Python) y API (Rust) | `docs/despliegue.md` |

---

## 1. Cómo encaja todo

```
 Excel del reto ──► pipeline Python ──► results/ (JSON) ──► release de GitHub (zip)
                                                                  │
                                                     se descarga al construir
                                                                  ▼
 Navegador ──HTTPS──► Vercel (frontend estático)        Render (contenedor Docker)
     │                                                   backend Rust + results/
     └──────────── llamadas /api directas (CORS) ──────► https://<backend>.onrender.com
                                                                  ▲
 Teléfono (#/control) ── daño / reparación ───────────────────────┤
 ESP32 ── latido cada 2 s (HTTPS) ────────────────────────────────┘
```

- **El backend no lee el Excel.** Sirve `results/`, la salida del pipeline. Los servidores en la nube no tienen el Excel, así que la imagen de Docker descarga `results/` de una **release de GitHub** al construirse.
- **El frontend es estático.** Vercel solo sirve HTML, JS e imágenes. El navegador llama al backend directamente, así que la consulta larga de la capa en vivo (hasta 30 s) no pasa por los límites de tiempo de Vercel.
- **La capa en vivo vive en la memoria del backend.** Los daños, reparaciones y latidos se pierden si Render reinicia o duerme el servicio. Las cifras del análisis (P0/P1/P2, KPIs) no cambian nunca.

---

## 2. Antes de empezar

| Necesitas | Para qué |
|---|---|
| Cuenta de [GitHub](https://github.com) con acceso a ambos repositorios | Releases y conexión con Render y Vercel |
| Cuenta de [Render](https://render.com) | Backend |
| Cuenta de [Vercel](https://vercel.com) | Frontend |
| `Hackathon_Datos_Reto_de_Bodegas.xlsx` | Generar `results/` (solo quien publica la corrida) |
| Python 3.11+ | Correr el pipeline (solo quien publica la corrida) |

> ⚠️ **El repositorio del backend es público.** Una release deja a disposición de cualquiera los datos derivados del Excel: stock, demanda, costos y órdenes por material. Los datos del reto son sintéticos, pero confirma con el equipo antes de publicar. Si no se puede publicar, usa la [alternativa privada](#alternativa-sin-release-pública).

---

## 3. Paso 1: publicar la corrida de resultados

Hazlo cada vez que cambien los datos o los modelos. Si ya existe una release con el código actual, salta al paso 2.

```powershell
cd backend-econova
git pull                                   # el código debe estar ya en main: el run_id lleva el commit

python -m venv .venv
.venv\Scripts\pip install -r analytics\requirements.txt
.venv\Scripts\python analytics\run.py --excel Hackathon_Datos_Reto_de_Bodegas.xlsx --out results
```

El pipeline tarda unos 2 minutos e imprime el `run_id` (por ejemplo, `20261212-120611-585a2a1`). Después:

```powershell
.venv\Scripts\python analytics\guion.py    # regenera docs/guion_demo.md con las cifras nuevas
$RUN = (Get-Content results\meta.json -Raw | ConvertFrom-Json).manifest.run_id
New-Item -ItemType Directory -Force dist | Out-Null
.venv\Scripts\python -c "import shutil, sys; shutil.make_archive(sys.argv[1], 'zip', 'results')" "dist\results-$RUN"
```

> No uses `Compress-Archive`: en Windows PowerShell 5.1 guarda las rutas con `\` (`assets\ACT-001.json`), y el `unzip` de Linux del build las extrae como archivos sueltos con ese nombre en vez de carpetas. El comando de Python usa `/`.

Publica el zip:

- **Con `gh`:**
  ```powershell
  gh release create "results-$RUN" "dist\results-$RUN.zip" --target main --title "Resultados del pipeline — corrida $RUN" --notes "run_id $RUN"
  ```
- **Desde la web:** *Releases → Draft a new release*. Usa como tag `results-<run_id>` y adjunta el zip.

Copia la **URL de descarga del zip**. La necesitas en el paso 2:

```
https://github.com/GreisonCastilla/estuario_hackaton_econova/releases/download/results-<run_id>/results-<run_id>.zip
```

> El zip debe tener `meta.json` en la raíz (no dentro de una carpeta `results/`). El Dockerfile lo comprueba y falla si no lo encuentra.

---

## 4. Paso 2: backend en Render

El repositorio trae todo lo necesario:

| Archivo | Qué hace |
|---|---|
| `deploy/render.Dockerfile` | Compila el backend, descarga y valida el zip de `RESULTS_URL`, y produce una imagen Debian mínima con usuario sin privilegios |
| `render.yaml` | Blueprint: servicio web Docker con chequeo de salud en `/health` |

### Opción A: Blueprint (recomendada)

1. En Render: **New → Blueprint** y elige el repositorio `estuario_hackaton_econova`.
2. Render lee `render.yaml` y pide las variables marcadas como secretas:

   | Variable | Valor |
   |---|---|
   | `RESULTS_URL` | La URL del zip del paso 1 |
   | `CORS_ORIGINS` | Déjala vacía por ahora; se completa en el paso 4 |

3. **Apply**. La primera compilación de Rust tarda entre 5 y 10 minutos.

### Opción B: servicio manual

**New → Web Service** → repositorio del backend, con esta configuración:

| Campo | Valor |
|---|---|
| Language | Docker |
| Dockerfile Path | `./deploy/render.Dockerfile` |
| Docker Build Context | `.` |
| Health Check Path | `/health` |
| Variables | `RESULTS_URL`, `CORS_ORIGINS`, `RUST_LOG=info` |

No definas `PORT`: Render lo asigna y el backend lo lee solo.

### Verificar

Cambia `<backend>` por el nombre de tu servicio:

```powershell
curl https://<backend>.onrender.com/health        # 200 y {"run_id":"…","status":"ok"}
curl https://<backend>.onrender.com/api/meta      # run_id de la corrida publicada
curl https://<backend>.onrender.com/api/assets    # los 74 equipos ACT-xxx
```

Si `/api/meta` responde **503**, la imagen no trae `results/`: revisa `RESULTS_URL` y el log del build.

---

## 5. Paso 3: frontend en Vercel

1. En Vercel: **Add New → Project** e importa `ecopetrol-frontend-estuario`.
2. Vercel detecta Vite gracias a `vercel.json`. No cambies los comandos (`npm run build`, salida `dist`).
3. En **Environment Variables** agrega:

   | Variable | Valor | Entornos |
   |---|---|---|
   | `VITE_API_BASE` | `https://<backend>.onrender.com` (sin `/` final) | Production y Preview |

4. **Deploy**. Tarda alrededor de un minuto.

> Las variables `VITE_*` se incrustan en el JS **al compilar**. Si cambias `VITE_API_BASE`, hay que volver a desplegar (*Deployments → Redeploy*).

### Por qué Vercel funciona bien con esta app

- **Rutas con `#`** (`#/planta`, `#/control`): todo se sirve desde `index.html`, sin reescrituras.
- **Caché larga:** `vercel.json` marca los archivos de `/assets` (con hash) como inmutables durante un año, y las miniaturas `/thumbs` por un día.
- **Librerías en bloques aparte:** three.js (`vendor-3d`), recharts (`vendor-charts`) y React (`vendor-react`) se separan del código propio (~90 KB), así que un despliegue nuevo no obliga a descargarlas otra vez.
- **El 3D se dibuja en el navegador de cada usuario:** el servidor no influye en su rendimiento.

---

## 6. Paso 4: conectar los dos (CORS)

El backend solo acepta peticiones de orígenes conocidos:

1. Copia el dominio de Vercel, por ejemplo `https://ecopetrol-frontend-estuario.vercel.app`.
2. En Render → servicio → **Environment**, define:
   ```
   CORS_ORIGINS=https://ecopetrol-frontend-estuario.vercel.app
   ```
   Para varios dominios (producción y previews), sepáralos con comas: `https://a.vercel.app,https://b.vercel.app`.
3. Guarda. Render reinicia el servicio.

Para verificar, abre el dominio de Vercel. Debe pasar de «Conectando con el análisis…» a la planta, con «En vivo» en verde en la cabecera.

```powershell
# El backend debe devolver la cabecera Access-Control-Allow-Origin con tu dominio
curl -I -H "Origin: https://ecopetrol-frontend-estuario.vercel.app" https://<backend>.onrender.com/api/meta
```

---

## 7. Paso 5: capa en vivo (teléfono y ESP32)

### Teléfono

Abre `https://<tu-dominio>.vercel.app/#/control` en el celular. Desde ahí puedes:

- parar un equipo por daño, lo que consume una unidad del repuesto y recalcula la compra;
- repararlo;
- reiniciar la simulación.

La planta lo refleja en menos de un segundo.

### ESP32 con motores (SparkFun TB6612FNG)

Programa: `notas/esp32_motores/esp32_motores.ino` (repo del frontend). Los motores giran al encender y la placa envía un latido cada 2 s.

1. Arduino IDE → placa **ESP32 Dev Module** (paquete *esp32* de Espressif).
2. Ajusta en el código:
   ```cpp
   const char* WIFI_SSID = "TECNOSPARK";                       // red abierta
   const char* BACKEND   = "https://<backend>.onrender.com";   // o http://<IP-laptop>:8000 en local
   const char* ASSET_ID  = "ACT-007";                          // equipo que vigila
   ```
3. Cárgalo. En el monitor serie (115200) verás `Motores girando` y `Wi-Fi OK`.

| Evento | Resultado en la planta |
|---|---|
| La ESP32 deja de enviar latidos 6 s | El equipo se para por pérdida de comunicación |
| Vuelve el latido | «Reconectando» y, 4 s después, en marcha |
| Botón BOOT | Parada por daño (consume repuesto) |
| LED de la placa | Encendido mientras el equipo está parado |

> Con HTTPS (Render), la ESP32 no valida el certificado (`setInsecure()`); es aceptable para una demo. Si la red aísla a los clientes entre sí (común en redes abiertas), usa el backend de Render en vez del de la laptop.

---

## 8. Actualizar

| Cambio | Qué hacer |
|---|---|
| Código del frontend | `git push` a `main`: Vercel despliega solo |
| Código del backend | `git push` a `main`: Render reconstruye solo (`autoDeploy: true`) |
| Datos o modelos (cifras nuevas) | Paso 1 (nueva release) → cambia `RESULTS_URL` en Render → *Manual Deploy* |
| Dominio del frontend | Actualiza `CORS_ORIGINS` en Render |
| URL del backend | Actualiza `VITE_API_BASE` en Vercel y vuelve a desplegar |

---

## 9. Limitaciones y costos

| Tema | Detalle | Recomendación |
|---|---|---|
| Render gratuito se duerme | Tras 15 min sin tráfico se apaga; la primera visita tarda alrededor de 1 min | Para la demo, plan *Starter* o abrir la app unos minutos antes. Una ESP32 encendida lo mantiene despierto |
| Estado en vivo en memoria | Un reinicio o un despliegue borra daños y latidos | Esperado: es una simulación. P0/P1/P2 no cambian |
| Una sola instancia | La capa en vivo no se comparte entre réplicas | No escales a más de 1 instancia |
| Datos públicos | La release expone datos derivados del Excel | Ver la alternativa privada |
| Vercel Hobby | Uso personal y no comercial | Plan Pro si el proyecto lo requiere |

### Alternativa sin release pública

`RESULTS_URL` solo se usa **durante el build** y no tiene que ser de GitHub. Sube el zip a un almacenamiento privado que dé un enlace de descarga directa con caducidad (una URL firmada de S3, Google Cloud Storage o similar) y usa ese enlace como `RESULTS_URL`. La imagen guarda los datos y el enlace puede caducar después.

Otra opción, si tienes Docker: construir la imagen en tu equipo, subirla a un registro privado y crear en Render el servicio desde esa imagen (*Deploy an existing image*):

```powershell
docker build -f deploy/render.Dockerfile --build-arg RESULTS_URL=<url-del-zip> -t <registro>/rdop-backend:latest .
docker push <registro>/rdop-backend:latest
```

---

## 10. Solución de problemas

| Síntoma | Causa probable | Solución |
|---|---|---|
| Pantalla «No se puede conectar con el backend» | `VITE_API_BASE` vacía o mal escrita, o backend dormido | Revisa la variable en Vercel y vuelve a desplegar; abre `/health` del backend |
| Consola: *blocked by CORS policy* | El dominio no está en `CORS_ORIGINS` | Agrégalo exacto, con `https://` y sin `/` final |
| «El análisis aún no se ha ejecutado» (503) | La imagen no trae `results/` | Revisa `RESULTS_URL` y que el zip tenga `meta.json` en la raíz |
| Build de Render falla en «Falta RESULTS_URL» | Variable no definida | Defínela y vuelve a desplegar |
| La app carga y luego se queda sin datos en vivo | El backend se reinició (plan gratuito) | Recarga la página; el estado en vivo vuelve al inicial |
| La ESP32 imprime `Latido falló: -1` | Sin acceso al backend | Revisa la URL de `BACKEND`, la red y el firewall (puerto 8000 en local) |
| La ESP32 se conecta pero el equipo no cambia | `ASSET_ID` no existe | Usa un código `ACT-001` … `ACT-074` |

---

## 11. Lista de verificación final

- [ ] Release `results-<run_id>` publicada y `RESULTS_URL` apuntando a su zip
- [ ] `https://<backend>.onrender.com/health` responde 200
- [ ] `https://<backend>.onrender.com/api/meta` muestra el `run_id` esperado
- [ ] Vercel con `VITE_API_BASE` y desplegado después de definirla
- [ ] `CORS_ORIGINS` con el dominio de Vercel
- [ ] La app abre en la planta con «En vivo» en verde
- [ ] `#/control` en el teléfono para y repara un equipo
- [ ] La ESP32 aparece conectada en el mando y, al desenchufarla, el equipo se para a los ~6 s

---

## Desarrollo local (resumen)

```powershell
# Backend (repo estuario_hackaton_econova)
.venv\Scripts\python analytics\run.py --excel Hackathon_Datos_Reto_de_Bodegas.xlsx --out results
cd backend; $env:RESULTS_PATH="..\results"; cargo run --release      # http://localhost:8000

# Frontend (repo ecopetrol-frontend-estuario)
npm install; npm run dev                                              # http://localhost:5173 (proxy /api → :8000)
```

En Windows, Rust necesita las herramientas de C++ de Visual Studio (Build Tools o Community con «Desarrollo para el escritorio con C++»).
