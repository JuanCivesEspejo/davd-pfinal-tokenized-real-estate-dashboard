import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import joblib
import numpy as np
import pandas as pd

from src.ml.datos import cargar_datos, corte_temporal, crear_objetivos, crear_variables, ordenar_ventas
from src.ml.entrenamiento import entrenar_evaluar, guardar_resultados, predecir


RAIZ = Path(__file__).resolve().parents[1]
DATOS = RAIZ / "data/processed"


def ejemplo(n=80):
    """Datos sintéticos exclusivos de las pruebas; no se añaden a la captura real."""
    fechas = pd.date_range("2026-01-01", periods=n, freq="D", tz="UTC")
    ventas = pd.DataFrame({"chain_id": 137, "transaccion": [f"0x{i:064x}" for i in range(n)],
        "indice_evento": range(n), "bloque": range(100, 100 + n), "fecha_utc": fechas,
        "id_proyecto": ["A" if i % 2 == 0 else "B" for i in range(n)],
        "precio_por_token": [100 + 8 * (i % 2) + np.sin(i / 3) for i in range(n)],
        "cantidad_token": [1 + i % 3 for i in range(n)], "activo_pago": "USDT0",
        "contrato_pago": "0x" + "c" * 40, "estado_revision": "compraventa_verificada"})
    proyectos = pd.DataFrame([{"id_proyecto": p, "tipo_proyecto": "Préstamo promotor",
        "tipo_dividendo": "rendimientos mensuales", "ubicacion": "España" if p == "A" else "USA",
        "moneda": "EUR" if p == "A" else "USD", "emision_tokenizacion": "Emisión USA",
        "tiene_alquiler_previsto": False, "precio_emision": 100., "importe_proyecto": 100000.,
        "plazo_previsto_meses": 24., "rent_total_prevista": .2, "rent_anual_prevista": .1,
        "rent_recurrente_anual_prevista": .1, "plusvalia_prevista": 0., "tokens_publicados": 1000.,
        "fecha_lanzamiento": "2025-01-01", "fecha_inicio_renta_prevista": "2025-02-01",
        "fecha_fin_prevista": "2027-01-01"} for p in ["A", "B"]])
    return ordenar_ventas(ventas), proyectos


class PreparacionMLTest(unittest.TestCase):
    def test_precio_actual_y_futuro_no_entran_en_sus_variables(self):
        ventas, proyectos = ejemplo()
        original = crear_variables(ventas, proyectos)
        cambiadas = ventas.copy()
        cambiadas.loc[30:, "precio_por_token"] += 40
        actual = crear_variables(cambiadas, proyectos)
        pd.testing.assert_frame_equal(original.loc[:30], actual.loc[:30])
        self.assertNotEqual(original.loc[32, "precio_anterior"], actual.loc[32, "precio_anterior"])
        self.assertNotIn("precio_por_token", actual)
        self.assertNotIn("cantidad_pago", actual)

    def test_historial_excluye_todo_el_bloque_actual(self):
        ventas, proyectos = ejemplo(8)
        ventas.loc[:2, "id_proyecto"] = "A"
        ventas.loc[2, "bloque"] = ventas.loc[1, "bloque"]
        variables = crear_variables(ventas, proyectos)
        self.assertEqual(variables.loc[2, "n_previas"], 1)
        self.assertEqual(variables.loc[2, "precio_anterior"], ventas.loc[0, "precio_por_token"])
        self.assertEqual(variables.loc[2, "volumen_30d"], ventas.loc[0, "cantidad_token"])

    def test_media_tres_respeta_proyecto_y_deja_censurados_sin_precio(self):
        ventas, _ = ejemplo(6)
        objetivos = crear_objetivos(ventas)
        triple = objetivos["proximas_3_mean"]
        self.assertEqual(triple["componentes"], {0: [0, 2, 4], 1: [1, 3, 5]})
        self.assertAlmostEqual(triple["y"].loc[0], ventas.loc[[0, 2, 4], "precio_por_token"].mean())
        self.assertEqual(triple["disponible"].loc[0], 4)
        self.assertTrue(triple["y"].iloc[2:].isna().all())

    def test_corte_no_parte_un_bloque(self):
        ventas, _ = ejemplo()
        ventas.loc[63, "bloque"] = ventas.loc[64, "bloque"]
        self.assertEqual(corte_temporal(ventas, .8), 63)
        self.assertLess(ventas.iloc[:63]["bloque"].max(), ventas.iloc[63:]["bloque"].min())

    def test_rechaza_duplicados_activos_mezclados_y_proyecto_ausente(self):
        ventas, proyectos = ejemplo(8)
        with self.assertRaises(ValueError):
            ordenar_ventas(pd.concat([ventas, ventas.iloc[[0]]]))
        mezcladas = ventas.copy()
        mezcladas.loc[0, "contrato_pago"] = "0x" + "d" * 40
        with self.assertRaises(ValueError):
            ordenar_ventas(mezcladas)
        with self.assertRaises(ValueError):
            crear_variables(ventas, proyectos[proyectos["id_proyecto"].eq("A")])


class EntrenamientoMLTest(unittest.TestCase):
    def test_recetas_purgan_etiquetas_y_guardan_pipelines_reutilizables(self):
        ventas, proyectos = ejemplo()
        variables = crear_variables(ventas, proyectos)
        objetivos = crear_objetivos(ventas)
        with patch("requests.Session.request", side_effect=AssertionError("HTTP inesperado")):
            resultado = entrenar_evaluar(ventas, variables, objetivos)
        corte = resultado["corte"]
        self.assertEqual(corte, 64)
        for nombre, modelo in resultado["modelos"].items():
            filas = resultado["predicciones"][resultado["predicciones"]["modelo"].eq(nombre)]
            train = filas.loc[filas["particion"].eq("train"), "fila_origen"]
            test = filas.loc[filas["particion"].eq("test"), "fila_origen"]
            disponible = objetivos[modelo["objetivo"]]["disponible"]
            self.assertTrue(disponible.loc[train].lt(corte).all())
            self.assertTrue(test.ge(corte).all())
            scaler = modelo["modelo"].named_steps["prep"].named_transformers_["num"].named_steps["scale"]
            self.assertEqual(scaler.n_samples_seen_, len(train))
        with tempfile.TemporaryDirectory() as carpeta:
            salida = Path(carpeta)
            fuente = salida / "fuente.csv"
            ventas.to_csv(fuente, index=False)
            guardar_resultados(resultado, ventas, salida / "datos", salida / "modelos", [fuente])
            modelos = joblib.load(salida / "modelos/modelos.joblib")
            pred = predecir(modelos["svr_precio"], variables.iloc[64:])
            esperado = resultado["predicciones"].loc[
                resultado["predicciones"]["modelo"].eq("svr_precio") & resultado["predicciones"]["particion"].eq("test"), "prediccion"]
            np.testing.assert_allclose(pred, esperado)
            informe = json.loads((salida / "datos/informe.json").read_text(encoding="utf-8"))
            self.assertEqual(informe["ventas_fuente"], 80)


@unittest.skipUnless((DATOS / "experimentos_r2_1000/resultados.csv").is_file(), "Requiere las referencias locales del notebook.")
class ReproduccionNotebookTest(unittest.TestCase):
    def test_reproduce_variables_y_resultados_de_las_mil_ventas_sin_red(self):
        ventas, proyectos = cargar_datos(DATOS)
        variables = crear_variables(ventas, proyectos)
        anterior = pd.read_csv(DATOS / "experimentos_r2_1000/dataset_1000.csv")
        esperadas = anterior[list(variables.columns)].copy()
        for c in ["tipo_proyecto", "tipo_dividendo", "ubicacion", "moneda", "emision_tokenizacion", "tiene_alquiler_previsto", "id_proyecto"]:
            esperadas[c] = esperadas[c].map(lambda v: str(v) if pd.notna(v) else np.nan)
        pd.testing.assert_frame_equal(variables, esperadas, check_dtype=False, atol=1e-9, rtol=1e-10)
        with patch("requests.Session.request", side_effect=AssertionError("HTTP inesperado")):
            resultado = entrenar_evaluar(ventas, variables, crear_objetivos(ventas))
        referencia = pd.read_csv(DATOS / "experimentos_r2_1000/resultados.csv").set_index("experimento")
        modelos = resultado["resultados"].dropna(subset=["referencia_notebook"])
        self.assertEqual(len(ventas), 1000)
        for _, fila in modelos.iterrows():
            original = referencia.loc[fila["referencia_notebook"]]
            for c in ["cv_r2", "train_r2", "test_r2", "train_mae", "test_mae", "train_n", "test_n"]:
                self.assertAlmostEqual(fila[c], original[c], places=9, msg=f"{fila['modelo']} / {c}")


if __name__ == "__main__":
    unittest.main()
