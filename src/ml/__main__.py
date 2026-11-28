"""Prepara el dataset de precios y reproduce los modelos del notebook, usando datos locales."""

import argparse
from pathlib import Path

from .datos import cargar_datos, crear_objetivos, crear_variables, guardar_dataset


def main():
    raiz = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=raiz / "data/processed", help="Catálogo y subcarpeta polygon/dataset_precios.")
    parser.add_argument("--output", type=Path, default=raiz / "data/processed/ml_actual", help="Dataset y evaluación.")
    parser.add_argument("--models", type=Path, default=raiz / "models/precios", help="Pipelines entrenados.")
    parser.add_argument("--solo-datos", action="store_true", help="Preparar las variables y objetivos sin entrenar modelos.")
    args = parser.parse_args()
    ventas, proyectos = cargar_datos(args.data_dir)
    variables = crear_variables(ventas, proyectos)
    objetivos = crear_objetivos(ventas)
    guardar_dataset(ventas, variables, objetivos, args.output)
    print(f"Dataset preparado: {len(ventas)} ventas de {ventas['id_proyecto'].nunique()} proyectos.")
    print("Dataset:", (args.output / "dataset_ml.csv").resolve())
    if args.solo_datos:
        return
    from .entrenamiento import entrenar_evaluar, guardar_resultados

    ejecucion = entrenar_evaluar(ventas, variables, objetivos)
    guardar_resultados(ejecucion, ventas, args.output, args.models, [
        args.data_dir / "proyectos_catalogo.csv", args.data_dir / "polygon/dataset_precios/ventas_verificadas.csv"])
    columnas = ["modelo", "cv_r2", "train_r2", "test_r2", "test_mae", "train_n", "test_n"]
    print(ejecucion["resultados"].loc[ejecucion["resultados"]["referencia_notebook"].notna(), columnas].round(6).to_string(index=False))
    print("Modelos:", (args.models / "modelos.joblib").resolve())


if __name__ == "__main__":
    main()
