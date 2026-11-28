"""Recetas fijadas en el notebook: entrenamiento, validación temporal y test interno."""

import hashlib
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.base import clone
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import VotingRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.svm import SVR

from .datos import CATEGORICAS, VARIABLES_MIXTAS, VARIABLES_PRECIO, corte_temporal


def crear_pipeline(columnas: list[str], regresor) -> Pipeline:
    categoricas = [c for c in columnas if c in CATEGORICAS]
    numericas = [c for c in columnas if c not in categoricas]
    preparar = ColumnTransformer([
        ("num", Pipeline([("impute", SimpleImputer(strategy="median", add_indicator=True, keep_empty_features=True)),
                          ("scale", StandardScaler())]), numericas),
        ("cat", Pipeline([("impute", SimpleImputer(strategy="constant", fill_value="missing")),
                          ("onehot", OneHotEncoder(handle_unknown="ignore", sparse_output=False))]), categoricas),
    ])
    return Pipeline([("prep", preparar), ("reg", regresor)])


def recetas() -> dict:
    """Parámetros explícitos; no carga modelos antiguos ni selecciona usando el test."""
    configuraciones = {
        "svr_precio": ("precio", VARIABLES_PRECIO, SVR(C=10, epsilon=1.), None,
            "precio__max_cv_r2_con_train_ge_075"),
        "ensamble_precio": ("precio", VARIABLES_MIXTAS,
            VotingRegressor([("ridge", Ridge(alpha=100)), ("svr", SVR(C=1, epsilon=1.))], weights=[.5, .5]), None,
            "precio__max_cv_r2"),
        "ridge_media3": ("proximas_3_mean", VARIABLES_MIXTAS, Ridge(alpha=10), "precio_backoff",
            "proximas_3_mean__max_cv_r2"),
    }
    return {nombre: {"objetivo": objetivo, "columnas": list(columnas), "ancla": ancla,
        "modelo": crear_pipeline(columnas, regresor), "referencia_notebook": referencia,
        "unidad": "USDT0/token", "experimento_candidato": True}
        for nombre, (objetivo, columnas, regresor, ancla, referencia) in configuraciones.items()}


def ancla(info: dict, variables: pd.DataFrame, indices):
    return 0. if info["ancla"] is None else variables.loc[indices, info["ancla"]].fillna(100.).to_numpy()


def predecir(info: dict, variables: pd.DataFrame) -> np.ndarray:
    """Recibe las variables ya construidas con el historial anterior a la consulta."""
    return info["modelo"].predict(variables[info["columnas"]]) + ancla(info, variables, variables.index)


def ajustar(info: dict, variables: pd.DataFrame, objetivo: pd.Series, indices) -> dict:
    ajustado = {**info, "modelo": clone(info["modelo"])}
    ajustado["modelo"].fit(variables.loc[indices, info["columnas"]], objetivo.loc[indices] - ancla(info, variables, indices))
    return ajustado


def metricas(real, prediccion) -> dict:
    return {"r2": r2_score(real, prediccion), "mae": mean_absolute_error(real, prediccion),
            "rmse": root_mean_squared_error(real, prediccion), "n": len(real)}


def entrenar_evaluar(ventas: pd.DataFrame, variables: pd.DataFrame, objetivos: dict) -> dict:
    """Reproduce las tres recetas y sus cortes, sin búsqueda nueva de hiperparámetros."""
    corte = corte_temporal(ventas, .8)
    folds = [(corte_temporal(ventas, a), corte_temporal(ventas, b)) for a, b in [(.5, .6), (.6, .7), (.7, .8)]]
    resultados, predicciones, validacion, modelos = [], [], [], {}
    for nombre, info in recetas().items():
        especificacion = objetivos[info["objetivo"]]
        y, disponible = especificacion["y"], especificacion["disponible"]
        puntuaciones = []
        for fin_train, fin_val in folds:
            tr = variables.index[(variables.index < fin_train) & disponible.lt(fin_train)]
            va = variables.index[(variables.index >= fin_train) & (variables.index < fin_val) & disponible.lt(corte)]
            if len(tr) < 2 or len(va) < 2:
                raise ValueError(f"No hay etiquetas suficientes para validar {nombre}.")
            modelo = ajustar(info, variables, y, tr)
            medida = metricas(y.loc[va], predecir(modelo, variables.loc[va]))
            puntuaciones.append(medida["r2"])
            validacion.append({"modelo": nombre, "hasta_train": fin_train, "hasta_validacion": fin_val, **medida})
        tr = variables.index[(variables.index < corte) & disponible.lt(corte)]
        te = variables.index[(variables.index >= corte) & y.notna()]
        if len(tr) < 2 or len(te) < 2:
            raise ValueError(f"No hay etiquetas suficientes para evaluar {nombre}.")
        if info["objetivo"] == "proximas_3_mean":
            componentes = especificacion["componentes"]
            eventos_train = {e for i in tr for e in componentes[i]}
            eventos_test = {e for i in te for e in componentes[i]}
            if eventos_train & eventos_test:
                raise ValueError("Las etiquetas agregadas cruzan entrenamiento y test.")
        modelo = ajustar(info, variables, y, tr)
        modelos[nombre] = modelo
        fila = {"modelo": nombre, "objetivo": info["objetivo"], "referencia_notebook": info["referencia_notebook"], "cv_r2": float(np.mean(puntuaciones))}
        for particion, indices in [("train", tr), ("test", te)]:
            pred = predecir(modelo, variables.loc[indices])
            fila.update({f"{particion}_{k}": v for k, v in metricas(y.loc[indices], pred).items()})
            detalle = ventas.loc[indices, ["id_proyecto", "transaccion", "fecha_utc", "bloque"]].copy()
            detalle["fila_origen"] = indices
            detalle["modelo"], detalle["objetivo"], detalle["particion"] = nombre, info["objetivo"], particion
            detalle["real"], detalle["prediccion"] = y.loc[indices].to_numpy(), pred
            predicciones.append(detalle)
        fila["cumple_075_train_y_test"] = bool(fila["train_r2"] >= .75 and fila["test_r2"] >= .75)
        resultados.append(fila)
        for referencia, columna in [("ultimo_precio", "precio_anterior"), ("mediana_moneda", "mediana_moneda")]:
            pred = variables.loc[te, columna].fillna(variables.loc[te, "mediana_moneda"]).fillna(y.loc[tr].median())
            resultados.append({"modelo": f"{nombre}__referencia_{referencia}", "objetivo": info["objetivo"],
                **{f"test_{k}": v for k, v in metricas(y.loc[te], pred).items()}})
    return {"resultados": pd.DataFrame(resultados), "validacion": pd.DataFrame(validacion),
            "predicciones": pd.concat(predicciones, ignore_index=True), "modelos": modelos,
            "corte": corte, "folds": folds}


def guardar_resultados(ejecucion: dict, ventas: pd.DataFrame, salida: Path, carpeta_modelos: Path, fuentes: list[Path]) -> None:
    salida, carpeta_modelos = Path(salida), Path(carpeta_modelos)
    salida.mkdir(parents=True, exist_ok=True)
    carpeta_modelos.mkdir(parents=True, exist_ok=True)
    for nombre in ["resultados", "validacion", "predicciones"]:
        ejecucion[nombre].to_csv(salida / f"{nombre}.csv", index=False, encoding="utf-8-sig")
    joblib.dump(ejecucion["modelos"], carpeta_modelos / "modelos.joblib")
    corte = ejecucion["corte"]
    informe = {"ventas_fuente": len(ventas), "proyectos": int(ventas["id_proyecto"].nunique()),
        "corte_fila": corte, "corte_fecha": ventas.iloc[corte]["fecha_utc"].isoformat(),
        "corte_bloque": int(ventas.iloc[corte]["bloque"]), "folds": ejecucion["folds"],
        "unidad": "USDT0/token", "recetas_fijadas_sin_nueva_busqueda": True,
        "versiones": {"python": sys.version.split()[0], "numpy": np.__version__, "pandas": pd.__version__,
            "scikit-learn": sklearn.__version__, "joblib": joblib.__version__},
        "fuentes_sha256": {str(p.name): hashlib.sha256(p.read_bytes()).hexdigest() for p in fuentes},
        "limites": ["Catálogo actual; disponibilidad histórica de las previsiones no acreditada.",
            "Test interno con ventas ya estudiadas en experimentos anteriores.",
            "Historial actualizado secuencialmente con ventas anteriores del test, sin reajustar modelos.",
            "Precio por operación: estimación justo antes de una venta; difiere del precio a 30 días.",
            "Media de tres: tres ventas verificadas observadas, sin plazo fijo; etiquetas incompletas excluidas.",
            "Censo parcial y proyectos repetidos; no demuestra generalización a proyectos nunca vistos."]}
    (salida / "informe.json").write_text(json.dumps(informe, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
