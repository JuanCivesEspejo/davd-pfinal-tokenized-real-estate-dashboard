# Reental — mercado secundario inmobiliario

Proyecto para estudiar las compraventas de tokens inmobiliarios de Reental en Polygon y preparar un modelo que estime el precio ejecutado por token.

Está integrado el tratamiento de datos y el entrenamiento: descarga y limpieza del CSV, validación de compraventas, caché RPC, reanudación, variables históricas, separación temporal y evaluación de modelos. La captura local contiene **131 proyectos, 130 contratos válidos y 1.000 ventas verificadas de 79 proyectos**. Backend, API, dashboard y Render siguen pendientes.

## Estructura

```text
src/
├── etl.py                 # Punto de entrada y limpieza del CSV
├── polygon/
│   ├── __init__.py
│   └── etl.py             # Extracción y validación de compraventas
├── ml/
│   ├── datos.py           # Variables históricas, objetivos y dataset ML
│   ├── entrenamiento.py   # SVR, ensamble y Ridge; validación temporal
│   └── __main__.py        # Ejecución con python -m src.ml
├── api/                   # Reservado
└── dashboard/             # Reservado
data/
├── raw/
│   ├── proyectos_reental.csv
│   └── polygon/rpc/       # Respuestas originales por consulta y nodo
└── processed/
    ├── proyectos_catalogo.csv
    └── polygon/dataset_precios/
tests/
├── test_etl.py
├── test_ml.py
└── fixtures/compraventa_control.json
```

El desarrollo didáctico original permanece en la carpeta V2. `notebooks/01_preparacion_y_modelos.ipynb` utiliza los módulos integrados de este proyecto. Los scripts no dependen de V2, de `.build` ni de modelos previamente entrenados.

## Entorno

Desde la carpeta de la asignatura, en PowerShell:

```powershell
cd ".\DAVD Proyecto Final"
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

El entorno local ya existe. `requirements.txt` instala el tratamiento de datos y ML; `requirements-dev.txt` añade las herramientas del notebook y sus gráficos.

## Ejecutar

Solo el catálogo, usando el CSV local:

```powershell
.\.venv\Scripts\python.exe -m src.etl
```

Catálogo y compraventas, usando los datos y la caché locales:

```powershell
.\.venv\Scripts\python.exe -m src.etl --polygon --target-sales 1000
```

Este es el comando para reproducir la captura actual de 1.000 ventas. Si falta una respuesta RPC, muestra un error; para obtener consultas nuevas hay que añadir `--online`.

Para descargar el CSV público y permitir consultas RPC faltantes:

```powershell
.\.venv\Scripts\python.exe -m src.etl --download --polygon --online --target-sales 1000 --max-windows 1000
```

La descarga localiza el enlace CSV en [el track record de Reental](https://track-record.reental.co/). No se consultan fichas de inmuebles ni documentos PDF.

Después del ETL, preparar las variables y los objetivos sin entrenar:

```powershell
.\.venv\Scripts\python.exe -m src.ml --solo-datos
```

Preparar los datos, entrenar desde cero y evaluar las tres recetas del notebook:

```powershell
.\.venv\Scripts\python.exe -m src.ml
```

Estos comandos de ML solo leen archivos locales. `--data-dir` permite indicar otra carpeta con `proyectos_catalogo.csv` y `polygon/dataset_precios/ventas_verificadas.csv`; `--output` y `--models` cambian las carpetas de resultados. Los valores predeterminados son `data/processed/ml_actual/` y `models/precios/`. Las salidas de los experimentos anteriores permanecen separadas.

Se mantienen `--input` y `--output` para indicar otro CSV o carpeta de resultados. La extracción admite `--target-sales`, `--from-block`, `--to-block` y `--max-windows`. Los valores predeterminados son 100 ventas, bloques 60.000.000–97.870.204 y hasta 200 ventanas de 30.000 bloques por ejecución. El límite superior es fijo para reproducir la captura; no representa automáticamente el bloque actual. Un objetivo mayor depende del volumen disponible y de los límites de búsqueda. Las ventas existentes se conservan.

## Procesamiento y resultados

El flujo es: **CSV público → selección y conversión de variables → controles de calidad → contratos → eventos de mercado → recibos, bloques y decimales → compraventas verificadas → cruce con proyectos**.

El catálogo conserva fechas, importes, tasas y valores ausentes. Las rentabilidades se expresan como fracciones: `0.12` representa `12 %`. Las incidencias se señalan sin eliminar proyectos. Se generan:

- `proyectos_catalogo.csv`: 131 proyectos y 27 columnas, incluidas las características de explotación y rentabilidad prevista.
- `calidad_catalogo.csv`: tipos, ausentes y conversiones fallidas.
- `incidencias_catalogo.csv`: proyectos que requieren revisión.
- `contratos_polygon.csv`: 130 contratos con formato válido y sin duplicados.

Las salidas del mercado están en `data/processed/polygon/dataset_precios/`:

| Archivo | Contenido de la captura actual |
| --- | --- |
| `ventas_verificadas.csv` | 1.000 compraventas, 25 columnas; objetivo: precio por token. |
| `ventas_proyectos.csv` | Las mismas 1.000 ventas con el catálogo asociado, 50 columnas. |
| `revision_operaciones.csv` | 1.033 operaciones revisadas; 33 quedan sin precio. |
| `candidatos.csv` | 1.041 eventos únicos: 1.033 revisados, un control separado y siete pendientes. |
| `cobertura.csv` | 388 ventanas consultadas; se conservan sus límites y errores. |
| `resumen_proyectos.csv` | Conteos y fechas de los 79 proyectos con ventas verificadas. |
| `estado_reanudacion.json` | Revisiones terminadas, versión de reglas y firma del catálogo. |
| `consultas_usadas.json` | Nombres de las respuestas utilizadas, relativos a `data/raw/polygon/rpc/`. |
| `alcance.json` | Cobertura, objetivo, conteos y límites del dataset. |

Los candidatos se deduplican por red, transacción e índice del evento. El precio exige un cruce de órdenes del mercado observado, dos transferencias recíprocas, un proyecto del catálogo, cantidades positivas y un pago coincidente con el cruce. Se consultan los decimales del bloque correspondiente. Los casos ambiguos quedan sin precio. El gas POL se conserva separado.

Las respuestas y el estado se escriben primero en archivos temporales. Si Windows bloquea reemplazar un CSV, pero permite escribirlo, se copia el temporal completo y se conserva hasta terminar la copia; el estado JSON permite reconstruir la salida. Las consultas completadas se reutilizan y se aplican pausas y hasta tres intentos a las nuevas solicitudes. Si cambia el catálogo o la versión de reglas, el estado requiere revisión antes de reutilizarse. Se usa Tenderly para eventos históricos y dRPC para recibos, bloques y decimales.

## Características del proyecto para ML

Se han incorporado campos estructurados que ya estaban en el CSV original:

| Campo | Significado |
| --- | --- |
| `tipo_proyecto` | Compra + alquiler + venta, préstamo al promotor o flipping. |
| `tiene_alquiler_previsto` | Bandera derivada de la categoría «Compra + alquiler + venta»; los tipos desconocidos permanecen ausentes. |
| `tipo_dividendo` | Rendimientos mensuales, trimestrales, al final o combinados. |
| `emision_tokenizacion` | Categoría de emisión publicada: USA o España. |
| `rent_total_prevista` | Rentabilidad total prevista para el ciclo del proyecto. |
| `rent_recurrente_anual_prevista` | Rentabilidad recurrente anual prevista; puede proceder de alquiler o intereses según la tipología. |
| `plusvalia_prevista` | Rentabilidad prevista por plusvalía, sin convertirla en una tasa anual. |
| `fecha_inicio_renta_prevista` | Fecha estimada de inicio de rendimientos publicada en la captura. |

Se mantienen país, moneda, importe del proyecto, tokens publicados, precio de emisión, plazo y `rent_anual_prevista`. Esta última es la rentabilidad anualizada estimada publicada; no se presenta como una TIR financiera verificada. Los porcentajes conservan su escala de fracción y los ausentes no se convierten en cero.

Las ocho columnas nuevas están completas en las 1.000 ventas. Hay 526 ventas de préstamos al promotor, 343 de compra + alquiler + venta y 131 de flipping. Estas cifras cuentan operaciones, no proyectos independientes.

Son variables candidatas: el archivo actual no acredita qué versiones de las previsiones se conocían antes de cada venta. El estado actual, la rentabilidad real y las fechas de resultado posteriores quedan fuera de X.

## Preparación y modelos integrados

`src/ml/datos.py` reproduce el paso 12B: una fila por compraventa, ordenada por bloque e índice de evento. El historial excluye todo el bloque de la operación que se estima. Los conteos y volúmenes corresponden a ventas verificadas en la captura; las ventanas antiguas separadas no permiten inferir ausencia de ventas.

El SVR usa **40 variables**: características del proyecto, fechas relativas, tokens publicados, calendario, último precio, medias/medianas/desviaciones de las últimas 3, 5 y 10 ventas, media ponderada por recencia, actividad anterior y referencias históricas de proyectos de la misma moneda y tipología. El ensamble y Ridge añaden tres variables: descuento respecto a la referencia de su moneda, dispersión relativa y una referencia que combina historial del proyecto y de su moneda. Las listas exactas están en `VARIABLES_PRECIO` y `VARIABLES_MIXTAS`.

Los modelos se definen explícitamente en el código y se entrenan desde cero:

| Receta | Objetivo y método | R² train | R² test | MAE test, USDT0/token |
| --- | --- | ---: | ---: | ---: |
| `svr_precio` | Precio de una operación; SVR RBF, C=10, epsilon=1. | 0,759204 | 0,750748 | 2,548919 |
| `ensamble_precio` | Mismo precio; promedio de Ridge alpha=100 y SVR C=1. | 0,652547 | 0,756163 | 2,547036 |
| `ridge_media3` | Precio medio de tres ventas observadas; Ridge alpha=10 sobre el residual de una referencia histórica. | 0,799373 | 0,830093 | 2,159379 |

Estas cifras corresponden a la captura local de 1.000 ventas. El precio por operación se estima con la información disponible justo antes de esa operación: es un objetivo diferente del antiguo precio a 30 días. La media de tres incluye la operación de consulta y las dos siguientes del proyecto verificadas en la captura, sin plazo fijo. Las etiquetas incompletas permanecen ausentes.

La separación usa las primeras 800 ventas para desarrollo y las últimas 200 para test. Tres cortes temporales dentro del desarrollo reproducen la validación del notebook. Imputación, escalado y codificación se aprenden solo con entrenamiento. Durante test se incorporan las ventas anteriores a los historiales, sin reajustar los modelos. En el objetivo agregado se purgan etiquetas que terminan después del corte: quedan 659 consultas de entrenamiento y 106 de test, cuyas ventas componentes no se comparten entre particiones. Varias consultas pueden compartir componentes dentro de una misma partición.

Las recetas están fijadas; esta integración no repite la búsqueda de 368 configuraciones ni vuelve a seleccionar usando el test. El SVR se conservó para satisfacer el requisito de R² de entrenamiento ≥0,75; el ensamble obtuvo mejor validación media. Los R² medios de validación son **0,591514**, **0,649665** y **0,698516**, respectivamente. El resultado no se mantiene en todos los periodos. Además, el test es interno y contiene ventas estudiadas antes; falta confirmarlo con ventas nuevas y versiones históricas del catálogo.

Se generan:

- `data/processed/ml_actual/dataset_ml.csv`: las 1.000 filas con variables, objetivos y disponibilidad de las etiquetas.
- `variables.csv`: nombres, tipos y procedencia de las variables.
- `resultados.csv`, `validacion.csv` y `predicciones.csv`: métricas de modelos/referencias, cortes de validación y predicciones por operación.
- `informe.json`: versiones, fuentes con SHA256, corte temporal y límites del experimento.
- `models/precios/modelos.joblib`: tres pipelines ajustados con entrenamiento, sus columnas, objetivo, referencia y unidad.

La búsqueda amplia y los experimentos de rentabilidad publicada y precio a 30 días se mantienen como antecedentes locales. La integración utiliza las tres recetas vigentes y no copia los scripts temporales de exploración.

## Verificación

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Las pruebas de ETL comprueban la venta pública de control, operaciones ambiguas, recibos discordantes, caché sin red, guardado CSV y variables del catálogo. Las de ML verifican que el precio actual/futuro no entre en sus variables, que no se parta un bloque entre entrenamiento y test, que las etiquetas incompletas permanezcan ausentes y que los pipelines guardados reproduzcan sus predicciones. Con los datos locales también se contrastan las 1.000 ventas y las métricas del notebook. Las pruebas de la captura completa se omiten si sus archivos no están disponibles; el resto usa datos sintéticos exclusivamente de prueba.

## Alcance y próximos pasos

La muestra cubre un mercado, un contrato de pago y compraventas simples. Las 388 ventanas representan 11.320.000 bloques distintos; el censo sigue siendo parcial. Para esta ampliación se continuó antes del bloque 92.530.205, evitando volver a recorrer el tramo ya cubierto. Las ventas tienen fechas entre el 7 de noviembre de 2024 y el 23 de noviembre de 2026 y precios aproximados de 90–145 unidades del contrato USDT/USDT0 por token. La venta de control de 112 USDT0/token se verifica aparte y no aumenta el dataset.

El precio se denomina en unidades del contrato USDT/USDT0 por token. USDT0 es su etiqueta actual; no se convierte a EUR. El cruce con el catálogo usa su captura actual y no acredita la disponibilidad histórica de las previsiones. Las rentabilidades anualizadas publicadas no son TIR financieras reconstruidas con flujos fechados.

Queda ampliar y comprobar el volumen disponible hacia 5.000–10.000 ventas, validar con información histórica y ventas nuevas, y construir backend, API, dashboard y despliegue en Render.

Los datos completos, resultados, modelos y `.venv` quedan excluidos mediante `.gitignore`. La pequeña captura pública de control en `tests/fixtures/` permite comprobar las reglas sin descargar el histórico completo.
