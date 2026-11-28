"""Variables y objetivos de los experimentos de precios del notebook."""

from pathlib import Path

import numpy as np
import pandas as pd


CATEGORICAS = ["tipo_proyecto", "tipo_dividendo", "ubicacion", "moneda",
               "emision_tokenizacion", "tiene_alquiler_previsto"]
PROYECTO = CATEGORICAS + ["precio_emision", "importe_proyecto", "plazo_previsto_meses",
    "rent_total_prevista", "rent_anual_prevista", "rent_recurrente_anual_prevista", "plusvalia_prevista"]
BASE = PROYECTO + ["id_proyecto", "antiguedad_dias", "dias_hasta_renta_prevista",
    "dias_hasta_fin_previsto", "tokens_publicados", "tiempo", "mes", "dia_semana", "n_previas",
    "ventas_30d", "volumen_30d", "precio_anterior", "antiguedad_precio", "mediana_moneda",
    "media_moneda", "mediana_moneda_30d", "mediana_tipo"] + [
    f"{estadistico}_{n}" for n in [3, 5, 10] for estadistico in ["media", "mediana", "sd"]
] + ["ewma", "ultimo_menos_moneda"]
VARIABLES_PRECIO = [c for c in BASE if c != "id_proyecto"]
VARIABLES_MIXTAS = VARIABLES_PRECIO + ["descuento_historico", "dispersion_relativa", "precio_backoff"]
FECHAS_PROYECTO = ["fecha_lanzamiento", "fecha_inicio_renta_prevista", "fecha_fin_prevista"]


def cargar_datos(carpeta: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Lee el catálogo limpio y las ventas verificadas del proyecto, sin red."""
    carpeta = Path(carpeta)
    ventas = pd.read_csv(carpeta / "polygon/dataset_precios/ventas_verificadas.csv")
    proyectos = pd.read_csv(carpeta / "proyectos_catalogo.csv")
    return ordenar_ventas(ventas), proyectos


def ordenar_ventas(ventas: pd.DataFrame) -> pd.DataFrame:
    ventas = ventas.copy()
    if ventas.empty or ventas.duplicated(["chain_id", "transaccion", "indice_evento"]).any():
        raise ValueError("Las ventas están vacías o contienen eventos duplicados.")
    if not ventas["chain_id"].eq(137).all() or not ventas["activo_pago"].isin(["USDT", "USDT0"]).all():
        raise ValueError("Este experimento requiere Polygon y pagos del contrato USDT/USDT0.")
    if not ventas["estado_revision"].eq("compraventa_verificada").all():
        raise ValueError("Solo se admiten compraventas verificadas.")
    if ventas["contrato_pago"].str.lower().nunique() != 1:
        raise ValueError("No se pueden mezclar contratos de pago sin una conversión explícita.")
    ventas["fecha_utc"] = pd.to_datetime(ventas["fecha_utc"], utc=True, errors="raise")
    for c in ["precio_por_token", "cantidad_token"]:
        ventas[c] = pd.to_numeric(ventas[c], errors="raise")
        if not (np.isfinite(ventas[c]) & ventas[c].gt(0)).all():
            raise ValueError(f"{c} debe contener valores positivos y finitos.")
    ventas = ventas.sort_values(["bloque", "indice_evento"]).reset_index(drop=True)
    if ventas["fecha_utc"].isna().any() or not ventas["fecha_utc"].is_monotonic_increasing:
        raise ValueError("Las fechas de las ventas no concuerdan con el orden de los bloques.")
    return ventas


def crear_variables(ventas: pd.DataFrame, proyectos: pd.DataFrame) -> pd.DataFrame:
    """Reproduce las variables del paso 12B: historial de bloques estrictamente anteriores."""
    proyectos = proyectos.copy()
    for c in FECHAS_PROYECTO:
        proyectos[c] = pd.to_datetime(proyectos[c], utc=True, errors="coerce")
    columnas = ["id_proyecto"] + PROYECTO + FECHAS_PROYECTO + ["tokens_publicados"]
    unidas = ventas.merge(proyectos[columnas], on="id_proyecto", validate="many_to_one", indicator=True)
    if not unidas["_merge"].eq("both").all():
        raise ValueError("Hay ventas sin un proyecto identificable en el catálogo.")
    filas = []
    for _, r in unidas.iterrows():
        pasado = unidas.loc[unidas["bloque"].lt(r["bloque"])]
        h = pasado.loc[pasado["id_proyecto"].eq(r["id_proyecto"])]
        m = pasado.loc[pasado["moneda"].eq(r["moneda"])]
        m30 = m.loc[m["fecha_utc"].ge(r["fecha_utc"] - pd.Timedelta(days=30))]
        tipo = m.loc[m["tipo_proyecto"].eq(r["tipo_proyecto"])]
        reciente = h.loc[h["fecha_utc"].ge(r["fecha_utc"] - pd.Timedelta(days=30))]
        x = {c: r[c] for c in PROYECTO}
        x.update(id_proyecto=r["id_proyecto"], antiguedad_dias=(r["fecha_utc"] - r["fecha_lanzamiento"]).days,
            dias_hasta_renta_prevista=(r["fecha_inicio_renta_prevista"] - r["fecha_utc"]).days,
            dias_hasta_fin_previsto=(r["fecha_fin_prevista"] - r["fecha_utc"]).days,
            tokens_publicados=r["tokens_publicados"],
            tiempo=(r["fecha_utc"] - unidas["fecha_utc"].min()).total_seconds() / 86400,
            mes=r["fecha_utc"].month, dia_semana=r["fecha_utc"].day_of_week, n_previas=len(h),
            ventas_30d=len(reciente), volumen_30d=reciente["cantidad_token"].sum(),
            precio_anterior=h["precio_por_token"].iloc[-1] if len(h) else np.nan,
            antiguedad_precio=(r["fecha_utc"] - h["fecha_utc"].iloc[-1]).total_seconds() / 86400 if len(h) else np.nan,
            mediana_moneda=m["precio_por_token"].tail(50).median(),
            media_moneda=m["precio_por_token"].tail(50).mean(),
            mediana_moneda_30d=m30["precio_por_token"].median(), mediana_tipo=tipo["precio_por_token"].tail(50).median())
        for n in [3, 5, 10]:
            x.update({f"media_{n}": h["precio_por_token"].tail(n).mean(),
                f"mediana_{n}": h["precio_por_token"].tail(n).median(), f"sd_{n}": h["precio_por_token"].tail(n).std()})
        x["ewma"] = h["precio_por_token"].ewm(alpha=.3).mean().iloc[-1] if len(h) else np.nan
        x["ultimo_menos_moneda"] = x["precio_anterior"] - x["mediana_moneda_30d"]
        filas.append(x)
    variables = pd.DataFrame(filas, index=ventas.index)
    variables["descuento_historico"] = variables["precio_anterior"] / variables["mediana_moneda_30d"] - 1
    variables["dispersion_relativa"] = variables["sd_5"] / variables["media_5"]
    n = variables["n_previas"].clip(upper=10)
    variables["precio_backoff"] = ((variables["mediana_5"] * n + variables["mediana_moneda"] * 5) / (n + 5)).fillna(variables["mediana_moneda"])
    for c in CATEGORICAS + ["id_proyecto"]:
        variables[c] = variables[c].map(lambda v: str(v) if pd.notna(v) else np.nan)
    return variables


def crear_objetivos(ventas: pd.DataFrame) -> dict:
    """El objetivo agregado incluye la operación de consulta y las dos siguientes del proyecto."""
    indices = ventas.index
    media = pd.Series(np.nan, index=indices)
    disponible = pd.Series(np.nan, index=indices)
    componentes = {}
    for _, grupo in ventas.groupby("id_proyecto", sort=False):
        posiciones = list(grupo.index)
        for k in range(len(posiciones) - 2):
            ventas_objetivo = posiciones[k:k + 3]
            inicio = ventas_objetivo[0]
            media.loc[inicio] = ventas.loc[ventas_objetivo, "precio_por_token"].mean()
            disponible.loc[inicio] = ventas_objetivo[-1]
            componentes[inicio] = ventas_objetivo
    return {
        "precio": {"y": ventas["precio_por_token"].copy(), "disponible": pd.Series(np.arange(len(ventas)), index=indices)},
        "proximas_3_mean": {"y": media, "disponible": disponible, "componentes": componentes},
    }


def corte_temporal(ventas: pd.DataFrame, fraccion: float) -> int:
    """Mantiene juntos todos los eventos del mismo bloque."""
    posicion = int(len(ventas) * fraccion)
    if not 0 < posicion < len(ventas):
        raise ValueError("No hay observaciones suficientes para la separación temporal.")
    bloque = ventas.iloc[posicion]["bloque"]
    corte = int(ventas["bloque"].searchsorted(bloque, side="left"))
    if corte == 0:
        raise ValueError("No se puede separar el entrenamiento dentro de un único bloque.")
    return corte


def guardar_dataset(ventas: pd.DataFrame, variables: pd.DataFrame, objetivos: dict, salida: Path) -> None:
    salida = Path(salida)
    salida.mkdir(parents=True, exist_ok=True)
    tabla = ventas[["chain_id", "transaccion", "indice_evento", "bloque", "fecha_utc", "id_proyecto"]].copy()
    tabla = tabla.join(variables.drop(columns="id_proyecto"))
    for nombre, objetivo in objetivos.items():
        tabla[nombre] = objetivo["y"]
        tabla[f"{nombre}__disponible_fila"] = objetivo["disponible"]
    tabla.rename_axis("fila_origen").to_csv(salida / "dataset_ml.csv", encoding="utf-8-sig")
    catalogo = set(PROYECTO + FECHAS_PROYECTO + ["antiguedad_dias", "dias_hasta_renta_prevista", "dias_hasta_fin_previsto", "tokens_publicados"])
    pd.DataFrame([{"variable": c, "tipo": "categorica" if c in CATEGORICAS else "numerica",
        "fuente": "catalogo_actual_sin_historico_acreditado" if c in catalogo else "historial_o_fecha_de_consulta"}
        for c in VARIABLES_MIXTAS]).to_csv(salida / "variables.csv", index=False, encoding="utf-8-sig")
